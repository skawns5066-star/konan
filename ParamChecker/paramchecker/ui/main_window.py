"""메인 화면: ① 모델명 → ② TOP/BOTTOM → ③ 견본 선택 → [체크] → 결과 / [정확한 파라미터로 수정], ④ 과검 발생."""
import os
import shutil
import subprocess
import sys

from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (QApplication, QButtonGroup, QComboBox, QFileDialog, QHBoxLayout, QLabel,
                               QLineEdit, QMainWindow, QRadioButton, QScrollArea, QVBoxLayout, QWidget)

from .. import compare as C
from .. import config, fixer, i18n, logger, paths, samples, sync, targets
from ..i18n import LANGS, t
from ..mapping import NameMapper
from ..version import __version__
from . import other_dialogs as OD
from . import sample_dialogs as SD
from .common import GREEN, ORANGE, RED, Card, app_font, ask, button, message, stylesheet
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
    """공유 폴더 확인은 오래 걸릴 수 있어(네트워크 시간 초과) 별도 스레드에서 한다."""
    done = Signal(object)

    def __init__(self, root, check_specs=True):
        super().__init__()
        self.root, self.check_specs = root, check_specs

    def run(self):
        res = {"root": self.root, "error": None, "update": None, "changes": []}
        try:
            sync.probe(self.root)
            res["update"] = sync.app_update_available(sync.app_dir_of(self.root))
            if self.check_specs:
                st = sync.load_state()
                res["changes"] = sync.plan_sync(self.root, st)
                sync.save_state(st)
        except sync.ShareError as e:
            res["error"] = str(e)
        except Exception as e:      # noqa: BLE001 - 업데이트 확인 때문에 프로그램이 멈추면 안 된다
            res["error"] = "%s: %s" % (type(e).__name__, e)
        self.done.emit(res)


class MainWindow(QMainWindow):
    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        self.mapper = load_mapper()
        self.ips = targets.local_ipv4s()
        self.station = targets.detect_station(cfg.get("ip_map", []), self.ips)
        self.target = None          # (번호, 폴더이름, 전체경로)
        self.check = None
        self._threads = []
        logger.set_context(self.pc_log_text())
        self.resize(1500, 950)
        self.build_ui()
        if self.cfg.get("last_model"):
            self.find_target(quiet=True)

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
        outer.setContentsMargins(14, 10, 14, 8)

        # 위쪽 막대: 제목, 언어, 글자 크기
        top = QHBoxLayout()
        title = QLabel(t("app_title"))
        title.setStyleSheet("font-size:%dpt; font-weight:bold;" % (pt + 8))
        top.addWidget(title)
        top.addStretch(1)
        top.addWidget(QLabel(t("lang_label")))
        self.lang = QComboBox()
        for code, label in LANGS.items():
            self.lang.addItem(label, code)
        self.lang.setCurrentIndex(list(LANGS).index(i18n.get_lang()))
        self.lang.currentIndexChanged.connect(self.change_lang)
        top.addWidget(self.lang)
        top.addWidget(QLabel(t("font_size")))
        top.addWidget(button("A−", slot=lambda: self.change_font(-1)))
        top.addWidget(button("A+", slot=lambda: self.change_font(1)))
        outer.addLayout(top)

        body = QHBoxLayout()
        outer.addLayout(body, 1)

        # 왼쪽: 입력 카드들
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 6, 0)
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
        c3.lay.addWidget(button("⤴ " + t("btn_upload"), slot=self.sample_upload))
        lv.addWidget(c3)

        self.check_btn = button("✔  " + t("check_btn"), "big", self.on_check)
        self.check_btn.setMinimumHeight(70)
        lv.addWidget(self.check_btn)

        c4 = Card(t("relax_title"))
        c4.lay.addWidget(button(t("relax_btn"), "warn", self.open_relax))
        lv.addWidget(c4)

        c5 = Card(t("tools"))
        g1 = QHBoxLayout()
        g1.addWidget(button(t("logs_btn"), slot=self.open_logs))
        g1.addWidget(button(t("restore_btn"), slot=self.open_restore))
        g1.addWidget(button(t("settings_btn"), slot=self.open_settings))
        c5.lay.addLayout(g1)
        g2 = QHBoxLayout()
        g2.addWidget(button(t("update_check_btn"), slot=lambda: self.check_share(manual=True)))
        g2.addWidget(button(t("update_file_btn"), slot=self.update_from_folder))
        c5.lay.addLayout(g2)
        lv.addWidget(c5)
        lv.addStretch(1)
        ver = QLabel(t("version_label", v=__version__))
        ver.setObjectName("muted")
        lv.addWidget(ver)

        scroll = QScrollArea()
        scroll.setWidget(left)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setMinimumWidth(560)
        scroll.setMaximumWidth(700)
        body.addWidget(scroll)

        # 오른쪽: 결과
        right = Card(t("result_title"))
        self.banner = QLabel(t("result_placeholder"))
        self.banner.setAlignment(Qt.AlignCenter)
        self.banner.setWordWrap(True)
        self.banner.setMinimumHeight(90)
        self.set_banner("idle", t("result_placeholder"))
        right.lay.addWidget(self.banner)
        self.panel = ResultPanel("fix_btn", int(self.cfg.get("result_font_size", 15)))
        self.panel.fix_requested.connect(self.on_fix)
        self.panel.font_changed.connect(self.save_result_font)
        right.lay.addWidget(self.panel, 1)
        if self.mapper.errors and not self.mapper.params:
            warn = QLabel(t("mapping_missing"))
            warn.setWordWrap(True)
            warn.setStyleSheet("color:%s;" % ORANGE)
            right.lay.addWidget(warn)
        body.addWidget(right, 1)

        self.setCentralWidget(central)
        self.reload_samples(self.cfg.get("selected_sample"))
        self.show_target()
        if self.check is not None:
            self.show_check(self.check)

    def set_banner(self, kind, text):
        color = {"ok": GREEN, "diff": ORANGE, "fail": RED}.get(kind)
        pt = int(self.cfg.get("font_size", 14))
        if color:
            self.banner.setStyleSheet("background:%s; color:white; border-radius:14px; font-weight:bold;"
                                      "font-size:%dpt; padding:16px;" % (color, pt + (14 if kind == "ok" else 8)))
        else:
            self.banner.setStyleSheet("color:#6b7280; font-size:%dpt; padding:16px;" % (pt + 2))
        self.banner.setText(text)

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
        self.set_banner("idle", t("result_placeholder"))
        self.panel.set_items([])

    def show_target(self):
        if getattr(self, "target", None):
            txt = "✅ " + t("target_found", name=self.target[1]) + "\n" + self.target[2]
            if self.target_others:
                txt += "\n" + t("others_found", list=", ".join(self.target_others))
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

    def sample_add(self):
        n = SD.add_sample(self, self.cfg, samples.CAT_CORRECT, self.side())
        if n:
            self.reload_samples(n)

    def sample_edit(self):
        SD.edit_sample(self, self.cfg, samples.CAT_CORRECT, self.current_sample(), self.mapper, self.side())
        self.on_sample_changed()

    def sample_delete(self):
        if SD.delete_sample(self, self.cfg, samples.CAT_CORRECT, self.current_sample()):
            self.reload_samples()

    def sample_rename(self):
        n = SD.rename_sample(self, self.cfg, samples.CAT_CORRECT, self.current_sample())
        if n:
            self.reload_samples(n)

    def sample_upload(self):
        SD.upload_sample(self, self.cfg, samples.CAT_CORRECT, self.current_sample())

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
        if res is None:
            self.set_banner("idle", t("result_placeholder"))
            self.panel.set_items([])
            return
        self.show_check(res)

    def show_check(self, res):
        if res.ok:
            self.set_banner("ok", "✔  " + t("result_ok"))
        else:
            self.set_banner("diff", t("result_diff", n=len(res.items)))
        self.panel.set_items(res.items)

    def on_fix(self):
        sel = self.panel.selected()
        if not self.check or not sel:
            message(self, "warn", t("warn_title"), t("nothing_selected"))
            return
        if not ask(self, t("fix_btn"), t("fix_confirm", n=len(sel)), kind="warn"):
            return
        self.do_fix(self.check, sel, samples.CAT_CORRECT, self.current_sample(), self, "FIX")
        self.on_check()

    def do_fix(self, check, selected, cat, name, parent, action):
        report = fixer.apply_fix(check, selected, config.backup_root(self.cfg), self.target[1])
        OD.log_fix(action, report, "%s %s | 견본[%s]: %s | 선택 %d개" % (
            self.target[1], check.side, cat, name, len(selected)), self.cfg)
        OD.show_fix_report(parent, report, self.cfg, t("fix_success_title"))
        return report

    def open_relax(self):
        OD.RelaxDialog(self).exec()
        if self.check is not None:
            self.on_check()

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
        if self.check is not None:
            self.on_check()

    def open_settings(self):
        from .common import require_password
        if not require_password(self, self.cfg):
            return
        if OD.SettingsDialog(self, self.cfg).exec():
            self.station = targets.detect_station(self.cfg.get("ip_map", []), self.ips)
            logger.set_context(self.pc_log_text())
            self.find_target(quiet=True)
            self.build_ui()

    # ---------------------------------------------------------------- 업데이트 / 동기화
    def check_share(self, manual=False, root=None):
        root = root or config.share_root(self.cfg)
        if not root:
            if manual:
                message(self, "warn", t("update_check_btn"), t("update_unreachable", why="-"))
            return
        th = QThread(self)
        w = ShareWorker(root)
        w.moveToThread(th)
        th.started.connect(w.run)
        w.done.connect(lambda res: self.on_share_result(res, manual))
        w.done.connect(th.quit)
        th.finished.connect(lambda: self._threads.remove((th, w)) if (th, w) in self._threads else None)
        self._threads.append((th, w))
        th.start()

    def on_share_result(self, res, manual):
        if res["error"]:
            logger.log("UPDATE_CHECK", "공유 폴더 접속 실패: %s | %s" % (res["root"], res["error"]))
            if manual:
                message(self, "warn", t("update_check_btn"), t("update_unreachable", why=res["error"]))
            return
        if res["update"]:
            new, notes = res["update"]
            logger.log("UPDATE_CHECK", "새 버전 발견 %s (현재 %s) | %s" % (new, __version__, res["root"]))
            if ask(self, t("update_check_btn"), t("update_new", v=new), notes or ""):
                if self.apply_app_update(res["root"], new):
                    return
        elif manual:
            message(self, "info", t("update_check_btn"), t("update_latest", v=__version__))
        if res["changes"]:
            self.apply_share_changes(res["changes"])
        elif manual and res["update"] is None:
            pass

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

    def apply_share_changes(self, changes):
        d = OD.SyncDialog(self, changes)
        if not d.exec():
            logger.log("SYNC", "사용자가 받지 않음 (%d개)" % len(changes))
            return
        done, failed, bdir = sync.apply_sync(changes, config.backup_root(self.cfg))
        logger.log("SYNC", "받음 %d개, 실패 %d개, 백업: %s" % (len(done), len(failed), bdir or "-"),
                   ["받음: %s (%s)" % (c.rel, c.kind) for c in done] +
                   ["유지(이 PC): %s" % c.rel for c in changes if not c.use_share] +
                   ["실패: %s %s" % (c.rel, e) for c, e in failed])
        if any(c.what == "file" for c in done):
            i18n.reload()
            self.mapper = load_mapper()
        if failed:
            message(self, "error", t("sync_title"), t("sync_failed"), "\n".join("%s: %s" % (c.rel, e)
                                                                              for c, e in failed))
        elif done:
            message(self, "ok", t("sync_title"), t("sync_done", n=len(done)))
        self.build_ui()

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
