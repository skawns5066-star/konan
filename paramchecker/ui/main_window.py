"""메인 화면: 위 탭 [GV 설정 | 파라미터 체크] + 공통 막대(언어/글자 크기/비밀번호/설정/도구).

파라미터 체크: ① 모델명 → ② TOP/BOTTOM → ③ 견본 선택 → [체크] → 결과 팝업(선택 후 [정확한 파라미터로 수정]), ④ 과검 발생.
"""
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime

from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal, Slot
from PySide6.QtWidgets import (QApplication, QButtonGroup, QComboBox, QDialog, QFileDialog, QFrame, QHBoxLayout,
                               QLabel, QLineEdit, QMainWindow, QMenu, QPushButton, QRadioButton, QScrollArea, QStackedWidget,
                               QToolButton, QVBoxLayout, QWidget)

from .. import compare as C
from .. import config, fixer, i18n, logger, paths, samples, sync, targets
from ..i18n import LANGS, t
from ..mapping import NameMapper
from ..shared import Shared
from ..shared import set_current as set_current_shared
from ..version import __version__
from . import other_dialogs as OD
from . import sample_dialogs as SD
from .common import GRAY, GREEN, ORANGE, RED, Card, app_font, ask, button, message, stylesheet
from .gv_page import GvPage
from .results import ResultPanel


def mapping_file(name):
    for d in (paths.mapping_dir(), os.path.join(paths.resource_dir(), "mapping")):
        p = os.path.join(d, name)
        if os.path.isfile(p):
            return p
    return None


def load_mapper():
    return NameMapper(mapping_file("SpecTreeNode.xml"), mapping_file("SpecParameter.xml"))


class ShareWorker(QObject):
    """공유 폴더 작업은 오래 걸릴 수 있어(네트워크 시간 초과) 별도 스레드에서 한다.

    주의: 이 스레드에서는 화면(창, 메시지)을 절대 만들지 않는다. 결과는 done 신호로 보내고,
    받는 쪽(MainWindow.on_share_done)은 MainWindow 의 메서드라 Qt 가 화면 스레드에서 실행해 준다.
    """
    done = Signal(object)

    def __init__(self, root, backup_root, check_update=True, mode="share", manual=False):
        super().__init__()
        self.root, self.backup_root = root, backup_root
        self.check_update, self.mode, self.manual = check_update, mode, manual

    def run(self):
        res = {"root": self.root, "error": None, "update": None, "sync": None, "manual": self.manual,
               "mode": self.mode}
        try:
            sync.probe(self.root)
            if self.check_update:
                res["update"] = sync.app_update_available(sync.app_dir_of(self.root))
            if self.mode == "share":          # 공유 폴더: 견본 양방향 자동 동기화
                res["sync"] = sync.auto_sync(self.root, self.backup_root)
            elif self.mode == "usb":          # USB 업데이트 폴더: 받기만
                res["sync"] = sync.receive_from_folder(self.root, self.backup_root)
        except sync.ShareError as e:
            res["error"] = str(e)
        except Exception as e:      # noqa: BLE001 - 공유 폴더 때문에 프로그램이 멈추면 안 된다
            res["error"] = "%s: %s" % (type(e).__name__, e)
        self.done.emit(res)


class ResultDialog(QDialog):
    """체크 결과 팝업: 위에 OK/차이 표시, 아래 항목 목록(체크박스) + [정확한 파라미터로 수정]."""

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.resize(int(main.width() * 0.9), int(main.height() * 0.85))
        lay = QVBoxLayout(self)
        self.banner = QLabel("")
        self.banner.setAlignment(Qt.AlignCenter)
        self.banner.setWordWrap(True)
        self.banner.setMinimumHeight(80)
        lay.addWidget(self.banner)
        self.panel = ResultPanel("fix_btn", int(main.cfg.get("result_font_size", 15)))
        self.panel.fix_requested.connect(lambda: main.on_fix(self))
        self.panel.font_changed.connect(main.save_result_font)
        lay.addWidget(self.panel, 1)
        bar = QHBoxLayout()
        bar.addStretch(1)
        bar.addWidget(button(t("close"), slot=self.accept))
        lay.addLayout(bar)

    def set_result(self, res):
        m = self.main
        self.setWindowTitle(t("result_dialog_title", model="%s %s" % (m.target[1] if m.target else "", res.side)))
        pt = int(m.cfg.get("font_size", 14))
        if res.ok:
            color, text, size = GREEN, "✔  " + t("result_ok"), pt + 14
        else:
            color, text, size = ORANGE, t("result_diff", n=len(res.items)), pt + 8
        self.banner.setStyleSheet("background:%s; color:white; border-radius:14px; font-weight:bold;"
                                  "font-size:%dpt; padding:16px;" % (color, size))
        self.banner.setText(text)
        self.panel.set_items(res.items)


class MainWindow(QMainWindow):
    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        self.shared = Shared(cfg)
        set_current_shared(self.shared)
        self.mapper = load_mapper()
        self.ips = targets.local_ipv4s()
        self.station = targets.detect_station(cfg.get("ip_map", []), self.ips)
        self.target = None          # (번호, 폴더이름, 전체경로)
        self.check = None
        self.check_time = None
        self.result_dlg = None
        self._threads = []
        self.sync_timer = QTimer(self)               # 2분마다 견본 자동 동기화 (다른 PC 에서 바꾼 것 받기)
        self.sync_timer.setInterval(2 * 60 * 1000)
        self.sync_timer.timeout.connect(self.periodic_sync)
        self.sync_timer.start()
        self.settings_timer = QTimer(self)           # 1분마다 공통 설정(비밀번호, 창 크기, GV 항목) 동기화
        self.settings_timer.setInterval(60 * 1000)
        self.settings_timer.timeout.connect(self.periodic_settings_sync)
        self.settings_timer.start()
        logger.set_context(self.pc_log_text())
        self.build_ui()
        self.apply_window(first=True)
        if self.cfg.get("last_model"):
            self.find_target(quiet=True)

    # ---------------------------------------------------------------- 창 크기 (13대 공통)
    def apply_window(self, first=False):
        w = self.shared.window()
        scr = (self.screen() or QApplication.primaryScreen()).availableGeometry()
        self.setMinimumSize(0, 0)
        self.setMaximumSize(16777215, 16777215)
        if w["w"] > 0 and w["h"] > 0:
            size = (min(w["w"], scr.width()), min(w["h"], scr.height()))
        elif first:
            size = (int(scr.width() * 0.6), int(scr.height() * 0.7))
        else:
            size = None
        if size:
            if w["locked"] and w["w"] > 0:
                self.setFixedSize(*size)
            else:
                self.resize(*size)
            if first:
                self.move(scr.x() + (scr.width() - size[0]) // 2, scr.y() + max(0, (scr.height() - size[1]) // 2 - 20))
        self._applied_window = w

    def update_sync_label(self):
        if not hasattr(self, "sync_lbl"):
            return
        st = self.shared.state
        if st == "ok":
            txt, color = t("sync_status_ok", time=self.shared.synced_at.strftime("%H:%M")), "#065f46"
        elif st == "offline":
            txt, color = t("sync_status_offline"), ORANGE
        elif st == "busy":
            txt, color = t("sync_status_busy"), ORANGE
        else:
            txt, color = "", GRAY
        self.sync_lbl.setText(txt)
        self.sync_lbl.setStyleSheet("color:%s;" % color)
        if self.shared.window() != getattr(self, "_applied_window", None):
            self.apply_window()          # 다른 PC 에서 창 크기를 바꿨으면 바로 적용

    def periodic_settings_sync(self):
        """켜져 있는 동안에도 다른 PC 에서 바꾼 창 크기/비밀번호/GV 항목을 받는다 (예전에는 시작할 때와
        GV 메인 화면으로 돌아올 때만 맞춰서, 켜져 있는 PC 에는 창 크기가 반영되지 않았다)."""
        if QApplication.activeModalWidget() is not None:
            return                       # 창(설정, 비밀번호 입력 등)이 떠 있으면 다음 차례에
        before = json.dumps(self.shared.cfg.get("item_list"), sort_keys=True, ensure_ascii=False)
        self.shared.sync()
        self.update_sync_label()         # 창 크기가 바뀌었으면 여기서 바로 적용
        after = json.dumps(self.shared.cfg.get("item_list"), sort_keys=True, ensure_ascii=False)
        if before != after and self.gv_page.on_main_page():
            self.gv_page.show_main(sync=False)       # GV 항목 목록 새로 고침

    # ---------------------------------------------------------------- 정보
    def station_text(self):
        s = self.station
        if not s:
            return None
        side = t("side_" + str(s.get("side", "")).upper())
        idx = s.get("index") or ""
        line = t("line_n", n=s.get("line")) if s.get("line") else ""
        return ("%s %s%s (%s)" % (line, side, idx if s.get("side") == "TOP" else "", s.get("ip"))).strip()

    def pc_log_text(self):
        s = self.station
        if s:
            return "%s %d호기 %s%s" % (s.get("ip"), s.get("line") or 0, s.get("side"),
                                     s.get("index") or "" if s.get("side") == "TOP" else "")
        return "%s (목록에 없음)" % (",".join(self.ips) or "-")

    def side(self):
        if self.station:
            return str(self.station.get("side", "")).upper()
        return self.cfg.get("manual_side") or None

    # ---------------------------------------------------------------- 화면 구성
    def build_ui(self):
        pt = int(self.cfg.get("font_size", 14))
        QApplication.instance().setFont(app_font(pt))
        QApplication.instance().setStyleSheet(stylesheet(pt))
        self.setWindowTitle("%s  v%s" % (t("app_title"), __version__))
        central = QWidget()
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # 맨 위: 제목 + [GV 설정 | 파라미터 체크]
        head = QFrame()
        head.setObjectName("header")
        hh = QHBoxLayout(head)
        hh.setContentsMargins(16, 10, 16, 10)
        title = QLabel(t("app_title"))
        title.setStyleSheet("font-size:%dpt; font-weight:bold;" % (pt + 6))
        hh.addWidget(title)
        hh.addSpacing(24)
        self.tab_group = QButtonGroup(self)
        self.tab_btns = []
        for i, key in enumerate(("tab_gv", "tab_param")):
            b = button(t(key), "tab")
            b.setCheckable(True)
            self.tab_group.addButton(b, i)
            self.tab_btns.append(b)
            hh.addWidget(b)
        hh.addStretch(1)
        outer.addWidget(head)

        # 공통 막대: 언어, 글자 크기, 비밀번호 변경, 설정, 도구, 공유 상태, 버전
        bar = QFrame()
        bar.setObjectName("commonBar")
        bh = QHBoxLayout(bar)
        bh.setContentsMargins(16, 6, 16, 6)
        bh.addWidget(QLabel(t("lang_label")))
        self.lang = QComboBox()
        for code, label in LANGS.items():
            self.lang.addItem(label, code)
        self.lang.setCurrentIndex(list(LANGS).index(i18n.get_lang()))
        self.lang.currentIndexChanged.connect(self.change_lang)
        bh.addWidget(self.lang)
        bh.addSpacing(10)
        bh.addWidget(QLabel(t("font_size")))
        bh.addWidget(button("A−", slot=lambda: self.change_font(-1)))
        bh.addWidget(button("A+", slot=lambda: self.change_font(1)))
        bh.addSpacing(10)
        bh.addWidget(button("🔑 " + t("change_pw"), slot=lambda: OD.change_password(self, self.cfg)))
        bh.addWidget(button("⚙ " + t("settings_btn"), slot=self.open_settings))
        tools = QToolButton()
        tools.setText(t("tools_menu"))
        tools.setPopupMode(QToolButton.InstantPopup)
        tools.setStyleSheet("QToolButton { background:#f3f4f6; border:1px solid #cfd5df; border-radius:10px;"
                            " padding:8px 16px; } QToolButton::menu-indicator { image:none; }")
        menu = QMenu(tools)
        for key, fn in (("logs_btn", self.open_logs), ("restore_btn", self.open_restore),
                        ("update_check_btn", lambda: self.check_share(manual=True)),
                        ("update_file_btn", self.update_from_folder)):
            menu.addAction(t(key), fn)
        tools.setMenu(menu)
        bh.addWidget(tools)
        bh.addStretch(1)
        self.sync_lbl = QLabel("")
        bh.addWidget(self.sync_lbl)
        bh.addSpacing(12)
        ver = QLabel(t("version_label", v=__version__))
        ver.setObjectName("muted")
        bh.addWidget(ver)
        for wdg in [x for x in bar.children() + head.children() if isinstance(x, (QLabel, QPushButton, QToolButton, QComboBox))]:
            wdg.setMinimumWidth(wdg.sizeHint().width())       # 좁은 창에서도 글자가 잘리지 않게
        outer.addWidget(bar)

        self.stack = QStackedWidget()
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(14, 10, 14, 10)
        bl.addWidget(self.stack)
        outer.addWidget(body, 1)
        self.setCentralWidget(central)

        self.gv_page = GvPage(self)
        self.stack.addWidget(self.gv_page)
        self.stack.addWidget(self.build_param_page(pt))
        self.tab_group.idClicked.connect(self.set_tab)
        self.set_tab(1 if self.cfg.get("last_tab", "param") == "param" else 0, save=False)
        self.reload_samples(self.cfg.get("selected_sample"))
        self.show_target()
        self.update_sync_label()
        self.update_last_result()

    def set_tab(self, i, save=True):
        self.stack.setCurrentIndex(i)
        self.tab_btns[i].setChecked(True)
        if save:
            self.cfg["last_tab"] = "param" if i == 1 else "gv"
            config.save(self.cfg)

    def build_param_page(self, pt):
        col = QWidget()
        col.setMaximumWidth(820)
        lv = QVBoxLayout(col)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(10)

        c1 = Card(t("model_title"))
        h = QHBoxLayout()
        self.model = QLineEdit(self.cfg.get("last_model", ""))
        self.model.setPlaceholderText(t("model_placeholder"))
        self.model.returnPressed.connect(self.find_target)
        h.addWidget(self.model, 1)
        h.addWidget(button(t("find"), "primary", self.find_target))
        c1.lay.addLayout(h)
        self.target_lbl = QLabel("")
        self.target_lbl.setWordWrap(True)
        self.target_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        c1.lay.addWidget(self.target_lbl)
        lv.addWidget(c1)

        c2 = Card(t("side_title"))
        st = self.station_text()
        if st:
            lb = QLabel("🖥  " + st)
            lb.setStyleSheet("font-size:%dpt; font-weight:bold; color:#1d4ed8;" % (pt + 2))
            c2.lay.addWidget(lb)
        else:
            lb = QLabel(t("station_unknown", ips=", ".join(self.ips) or "-"))
            lb.setWordWrap(True)
            lb.setStyleSheet("color:%s;" % ORANGE)
            c2.lay.addWidget(lb)
            h = QHBoxLayout()
            self.side_group = QButtonGroup(self)
            for s in ("TOP", "BOTTOM"):
                r = QRadioButton("%s (%s)" % (s, t("side_" + s)))
                r.setChecked(self.cfg.get("manual_side") == s)
                r.toggled.connect(lambda on, x=s: on and self.set_manual_side(x))
                self.side_group.addButton(r)
                h.addWidget(r)
            h.addStretch(1)
            c2.lay.addLayout(h)
        lv.addWidget(c2)

        c3 = Card(t("sample_title"))
        self.sample = QComboBox()
        self.sample.currentIndexChanged.connect(self.on_sample_changed)
        c3.lay.addWidget(self.sample)
        self.sample_info = QLabel("")
        self.sample_info.setObjectName("muted")
        c3.lay.addWidget(self.sample_info)
        h = QHBoxLayout()
        for key, fn in (("btn_add", self.sample_add), ("btn_edit", self.sample_edit),
                        ("btn_delete", self.sample_delete), ("btn_rename", self.sample_rename)):
            h.addWidget(button(t(key), slot=fn))
        c3.lay.addLayout(h)
        self.spec_sync_lbl = QLabel(getattr(self, "_spec_sync_text", ""))
        self.spec_sync_lbl.setObjectName("muted")
        self.spec_sync_lbl.setWordWrap(True)
        self.spec_sync_lbl.setVisible(bool(self.spec_sync_lbl.text()))
        c3.lay.addWidget(self.spec_sync_lbl)
        lv.addWidget(c3)

        self.check_btn = button("✔  " + t("check_btn"), "big", self.on_check)
        self.check_btn.setMinimumHeight(70)
        lv.addWidget(self.check_btn)
        h = QHBoxLayout()
        self.last_lbl = QLabel("")
        self.last_lbl.setWordWrap(True)
        h.addWidget(self.last_lbl, 1)
        self.again_btn = button(t("show_result"), slot=self.show_result_dialog)
        h.addWidget(self.again_btn)
        lv.addLayout(h)

        c4 = Card(t("relax_title"))
        c4.lay.addWidget(button(t("relax_btn"), "warn", self.open_relax))
        lv.addWidget(c4)
        if self.mapper.errors and not self.mapper.params:
            warn = QLabel(t("mapping_missing"))
            warn.setWordWrap(True)
            warn.setStyleSheet("color:%s;" % ORANGE)
            lv.addWidget(warn)
        lv.addStretch(1)

        holder = QWidget()
        hz = QHBoxLayout(holder)
        hz.setContentsMargins(0, 0, 0, 0)
        hz.addStretch(1)
        hz.addWidget(col, 100)
        hz.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidget(holder)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        return scroll

    def update_last_result(self):
        if not hasattr(self, "last_lbl"):
            return
        res = self.check
        self.again_btn.setVisible(res is not None)
        if res is None:
            self.last_lbl.setText("")
            return
        txt = ("✔ " + t("result_ok")) if res.ok else t("result_diff", n=len(res.items))
        self.last_lbl.setText(t("last_result", time=self.check_time.strftime("%H:%M:%S"), text=txt))
        self.last_lbl.setStyleSheet("color:%s; font-weight:bold;" % (GREEN if res.ok else ORANGE))

    def change_lang(self):
        code = self.lang.currentData()
        i18n.set_lang(code)
        self.cfg["language"] = code
        config.save(self.cfg)
        QTimer.singleShot(0, self.build_ui)

    def change_font(self, d):
        self.cfg["font_size"] = max(10, min(28, int(self.cfg.get("font_size", 14)) + d))
        config.save(self.cfg)
        QTimer.singleShot(0, self.build_ui)

    def save_result_font(self, pt):
        self.cfg["result_font_size"] = pt
        config.save(self.cfg)

    def set_manual_side(self, s):
        self.cfg["manual_side"] = s
        config.save(self.cfg)
        logger.set_context(self.pc_log_text() + " 수동선택 " + s)
        self.on_sample_changed()

    # ---------------------------------------------------------------- 대상
    def find_target(self, quiet=False):
        model = self.model.text().strip()
        root = self.cfg.get("inspect_root", "")
        self.target = None
        self.target_err = None
        self.target_others = []
        if not model:
            self.target_err = t("need_model")
        elif not os.path.isdir(root):
            self.target_err = t("root_missing", path=root)
        else:
            lst = targets.find_model_folders(root, model)
            if lst:
                self.target = lst[0]
                self.target_others = [x[1] for x in lst[1:6]]
            else:
                self.target_err = t("target_none", model=model)
        if model and model != self.cfg.get("last_model"):
            self.cfg["last_model"] = model
            config.save(self.cfg)
        self.check = None
        self.show_target()
        self.update_last_result()

    def show_target(self):
        if getattr(self, "target", None):
            txt = "✅ " + t("target_found", name=self.target[1])     # 대상 폴더 이름 한 줄만
            self.target_lbl.setStyleSheet("color:#065f46;")
        else:
            txt = getattr(self, "target_err", None) or ""
            if txt:
                txt = "❌ " + txt
            self.target_lbl.setStyleSheet("color:%s;" % RED)
        self.target_lbl.setText(txt)

    # ---------------------------------------------------------------- 견본
    def reload_samples(self, select=None):
        names = samples.list_samples(samples.CAT_CORRECT)
        self.sample.blockSignals(True)
        self.sample.clear()
        self.sample.addItems(names)
        if names:
            self.sample.setCurrentIndex(names.index(select) if select in names else 0)
        self.sample.blockSignals(False)
        self.on_sample_changed()

    def current_sample(self):
        return self.sample.currentText() or None

    def on_sample_changed(self, *_):
        name = self.current_sample()
        if not name:
            self.sample_info.setText(t("no_samples"))
            return
        if name != self.cfg.get("selected_sample"):
            self.cfg["selected_sample"] = name
            config.save(self.cfg)
        meta = samples.read_meta(samples.CAT_CORRECT, name)
        sides = samples.sides_of(samples.CAT_CORRECT, name)
        txt = t("sample_info", sides=", ".join(sides) or "-", modified=meta.get("modified", "-"))
        side = self.side()
        if side and side not in sides:
            txt += "\n⚠ " + t("sample_no_side", side=side)
        self.sample_info.setText(txt)

    # 견본을 추가/수정/삭제/이름변경하면 바로 공유 폴더와 자동 동기화한다 (올리기 버튼 없음)
    def sample_add(self):
        n = SD.add_sample(self, self.cfg, samples.CAT_CORRECT, self.side())
        if n:
            self.reload_samples(n)
            self.sync_samples()

    def sample_edit(self):
        if SD.edit_sample(self, self.cfg, samples.CAT_CORRECT, self.current_sample(), self.mapper, self.side()):
            self.sync_samples()
        self.on_sample_changed()

    def sample_delete(self):
        if SD.delete_sample(self, self.cfg, samples.CAT_CORRECT, self.current_sample()):
            self.reload_samples()
            self.sync_samples()

    def sample_rename(self):
        n = SD.rename_sample(self, self.cfg, samples.CAT_CORRECT, self.current_sample())
        if n:
            self.reload_samples(n)
            self.sync_samples()

    # ---------------------------------------------------------------- 체크 / 수정
    def run_compare(self, cat, name, parent):
        """현재 대상과 견본(cat/name)을 비교. 준비가 안 되었으면 안내 후 None."""
        if not self.target:
            self.find_target(quiet=True)
        if not self.target:
            message(parent, "warn", t("warn_title"), getattr(self, "target_err", None) or t("need_model"))
            return None
        side = self.side()
        if not side:
            message(parent, "warn", t("warn_title"), t("need_side"))
            return None
        if not name:
            message(parent, "warn", t("warn_title"), t("need_sample"))
            return None
        sdir = os.path.join(samples.sample_dir(cat, name), side)
        if side not in samples.sides_of(cat, name):
            message(parent, "warn", t("warn_title"), t("sample_no_side", side=side))
            return None
        tdir = os.path.join(self.target[2], side)
        if not os.path.isdir(tdir):
            message(parent, "error", t("error_title"), t("target_side_missing", side=side, path=tdir))
            return None
        res = C.compare_side(tdir, sdir, self.mapper, side)
        lines = [C.describe(i, OD._ko_tr) for i in res.items]
        logger.log("CHECK" if cat == samples.CAT_CORRECT else "RELAX_PREVIEW",
                   "%s %s | 견본[%s]: %s | 결과: %s" % (
                       self.target[1], side, cat, name, "OK" if res.ok else "차이 %d건" % len(res.items)), lines)
        return res

    def on_check(self):
        res = self.run_compare(samples.CAT_CORRECT, self.current_sample(), self)
        self.check = res
        self.check_time = datetime.now()
        self.update_last_result()
        if res is not None:
            self.show_result_dialog()

    def show_result_dialog(self):
        """결과를 팝업으로. 이미 떠 있으면(수정 후 다시 체크) 내용만 바꾼다."""
        if self.check is None:
            return
        if self.result_dlg is not None:
            self.result_dlg.set_result(self.check)
            return
        d = ResultDialog(self)
        d.set_result(self.check)
        self.result_dlg = d
        try:
            d.exec()
        finally:
            self.result_dlg = None

    def on_fix(self, parent=None):
        parent = parent or self
        sel = self.result_dlg.panel.selected() if self.result_dlg else []
        if not self.check or not sel:
            message(parent, "warn", t("warn_title"), t("nothing_selected"))
            return
        if not ask(parent, t("fix_btn"), t("fix_confirm", n=len(sel)), kind="warn"):
            return
        self.do_fix(self.check, sel, samples.CAT_CORRECT, self.current_sample(), parent, "FIX")
        self.on_check()

    def do_fix(self, check, selected, cat, name, parent, action):
        report = fixer.apply_fix(check, selected, config.backup_root(self.cfg), self.target[1])
        OD.log_fix(action, report, "%s %s | 견본[%s]: %s | 선택 %d개" % (
            self.target[1], check.side, cat, name, len(selected)), self.cfg)
        OD.show_fix_report(parent, report, self.cfg, t("fix_success_title"))
        return report

    def open_relax(self):
        OD.RelaxDialog(self).exec()
        self.mark_check_stale()

    def mark_check_stale(self):
        """과검 발생 / 백업 복원 창을 닫은 뒤: 파일이 바뀌었을 수 있으므로 지난 체크 결과만 지운다.
        결과 팝업은 사용자가 [체크] 를 눌렀을 때만 뜬다 (여기서 다시 체크하거나 팝업을 띄우지 않는다)."""
        if self.check is not None:
            self.check = None
            self.update_last_result()

    # ---------------------------------------------------------------- 도구
    def open_logs(self):
        d = paths.logs_dir()
        os.makedirs(d, exist_ok=True)
        if sys.platform.startswith("win"):
            os.startfile(d)        # noqa: S606
        else:
            subprocess.Popen(["xdg-open", d])

    def open_restore(self):
        if not self.target:
            self.find_target(quiet=True)
        if not self.target:
            message(self, "warn", t("warn_title"), getattr(self, "target_err", None) or t("need_model"))
            return
        OD.RestoreDialog(self, self.cfg, self.target[1], self.target[2]).exec()
        self.mark_check_stale()

    def open_settings(self):
        from .common import require_password
        if not require_password(self, self.cfg):
            return
        if OD.SettingsDialog(self, self.cfg, self.shared).exec():
            self.apply_window()
            self.station = targets.detect_station(self.cfg.get("ip_map", []), self.ips)
            logger.set_context(self.pc_log_text())
            self.find_target(quiet=True)
            self.build_ui()

    # ---------------------------------------------------------------- 업데이트 / 동기화
    def check_share(self, manual=False, root=None):
        """시작할 때 / [업데이트 확인]: 새 버전 확인 + 견본 자동 동기화. root 를 주면 USB 업데이트 폴더."""
        usb = root is not None
        root = root or config.share_root(self.cfg)
        if not root:
            if manual:
                message(self, "warn", t("update_check_btn"), t("update_unreachable", why="-"))
            return
        self.start_share_worker(root, check_update=True, mode="usb" if usb else "share", manual=manual)

    def sync_samples(self):
        """견본을 바꾼 직후 / 2분마다: 공유 폴더와 견본 자동 동기화 (업데이트 확인은 안 함)."""
        root = config.share_root(self.cfg)
        if root:
            self.start_share_worker(root, check_update=False, mode="share", manual=False)

    def periodic_sync(self):
        # 창(견본 수정 등)이 떠 있는 동안에는 그 견본을 바꾸지 않도록 건너뛴다
        if QApplication.activeModalWidget() is None:
            self.sync_samples()

    def start_share_worker(self, root, check_update, mode, manual):
        if mode == "share" and any(w.mode == "share" for _t, w in self._threads):
            self._sync_again = True        # 이미 동기화 중이면 끝난 뒤 한 번 더
            return
        th = QThread(self)
        w = ShareWorker(root, config.backup_root(self.cfg), check_update, mode, manual)
        w.moveToThread(th)
        th.started.connect(w.run)
        # 반드시 '메서드'에 연결한다. 예전에는 lambda 에 연결해서 결과 처리(받아오기 창, 화면 다시 만들기)가
        # 작업 스레드에서 실행됐고, 화면을 화면 스레드가 아닌 곳에서 건드려 프로그램이 바로 꺼졌다.
        w.done.connect(self.on_share_done)
        w.done.connect(th.quit)
        th.finished.connect(self.cleanup_threads)
        self._threads.append((th, w))
        th.start()

    def cleanup_threads(self):
        self._threads = [(th, w) for th, w in self._threads if th.isRunning()]

    @Slot(object)
    def on_share_done(self, res):
        """작업 스레드의 결과를 화면 스레드에서 처리한다."""
        manual = res["manual"]
        if res["error"]:
            logger.log("UPDATE_CHECK" if manual else "SYNC", "공유 폴더 접속 실패: %s | %s" % (res["root"], res["error"]))
            if manual:
                message(self, "warn", t("update_check_btn"), t("update_unreachable", why=res["error"]))
            self.set_spec_sync_text(t("spec_sync_offline"), ORANGE)
            return
        rep = res["sync"]
        if rep is not None and rep.busy:
            QTimer.singleShot(15000, self.sync_samples)     # 다른 PC 가 동기화 중 -> 15초 뒤 다시
        elif rep is not None:
            self.after_spec_sync(rep, res["mode"])
        if res["mode"] == "share" and getattr(self, "_sync_again", False):
            self._sync_again = False
            QTimer.singleShot(500, self.sync_samples)
        if res["update"]:
            new, notes = res["update"]
            logger.log("UPDATE_CHECK", "새 버전 발견 %s (현재 %s) | %s" % (new, __version__, res["root"]))
            if ask(self, t("update_check_btn"), t("update_new", v=new), notes or ""):
                self.apply_app_update(res["root"], new)
        elif manual:
            message(self, "info", t("update_check_btn"), t("update_latest", v=__version__))

    def set_spec_sync_text(self, txt, color=GRAY):
        self._spec_sync_text = txt
        if getattr(self, "spec_sync_lbl", None) is not None:
            self.spec_sync_lbl.setText(txt)
            self.spec_sync_lbl.setVisible(bool(txt))
            self.spec_sync_lbl.setStyleSheet("color:%s;" % color)

    def after_spec_sync(self, rep, mode):
        """자동 동기화 결과: 로그를 남기고, 이 PC 견본이 바뀌었으면 목록/이름 매핑을 다시 읽는다 (묻는 창 없음)."""
        if rep:
            logger.log("SYNC" if mode == "share" else "UPDATE_FILE",
                       "견본 자동 동기화: 받음 %d, 올림 %d, 삭제 %d, 파일 %d, 실패 %d" % (
                           len(rep.downloaded), len(rep.uploaded), len(rep.deleted_local) + len(rep.deleted_share),
                           len(rep.files), len(rep.failed)), rep.lines())
        if rep.files:
            i18n.reload()
            self.mapper = load_mapper()
        if rep.changed_local and getattr(self, "sample", None) is not None:
            self.reload_samples(self.current_sample())
        now = datetime.now().strftime("%H:%M")
        if rep.failed:
            self.set_spec_sync_text(t("spec_sync_failed", time=now, n=len(rep.failed)), RED)
        else:
            self.set_spec_sync_text(t("spec_sync_ok", time=now), GRAY)

    def apply_app_update(self, root, new):
        if not getattr(sys, "frozen", False):
            message(self, "info", t("update_check_btn"), t("update_not_exe"))
            return False
        try:
            new_exe = sync.stage_update(sync.app_dir_of(root), paths.app_dir())
            sync.launch_updater(paths.app_dir(), new_exe, new)
        except (sync.ShareError, OSError) as e:
            logger.log("UPDATE", "실패: %s" % e)
            message(self, "error", t("update_check_btn"), t("update_failed", why=str(e)))
            return False
        logger.log("UPDATE", "업데이트 시작 %s -> %s (Updater.exe 실행, 프로그램 종료)" % (__version__, new))
        QApplication.instance().quit()
        return True

    def update_from_folder(self):
        p = QFileDialog.getExistingDirectory(self, t("update_file_btn"))
        if not p:
            return
        root = sync.resolve_update_root(os.path.normpath(p))
        if not root:
            message(self, "warn", t("update_file_btn"), t("update_folder_invalid"))
            return
        logger.log("UPDATE_FILE", "수동 업데이트 폴더: %s" % root)
        self.check_share(manual=True, root=root)


def maybe_copy_local(parent):
    """공유 폴더(UNC)에서 바로 실행했으면 로컬로 복사해서 실행하도록 권한다. 복사 후 True(종료)."""
    if not getattr(sys, "frozen", False) or not paths.is_unc(paths.app_dir()):
        return False
    local = r"C:\ParamChecker"
    if not ask(parent, t("app_title"), t("unc_run", path=local)):
        return False
    try:
        os.makedirs(local, exist_ok=True)
        for fn in ("ParamChecker.exe", "Updater.exe", "version.txt", "CHANGELOG.md"):
            src = os.path.join(paths.app_dir(), fn)
            if os.path.isfile(src):
                shutil.copy2(src, os.path.join(local, fn))
        subprocess.Popen([os.path.join(local, "ParamChecker.exe")], cwd=local, close_fds=True)
        return True
    except OSError as e:
        message(parent, "error", t("error_title"), str(e))
        return False
