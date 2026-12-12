"""[GV 설정] 탭: 기존 LightGV 프로그램과 같은 흐름을 PySide6 화면으로.

메인(모델명, 기본 목표 GV, BT/ABF 항목 목록) → 항목 더블클릭 → 파라미터/GV 표 → 저장(같은 화면 유지) → 메인
계산/파일 처리는 gv.core (기존 light_spec_core 그대로), 공유 설정은 shared.Shared.
"""
import os
import re
from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget, QScrollArea, QSpinBox, QStackedWidget, QTabWidget,
                               QVBoxLayout, QWidget)

from .. import logger
from ..gv import core
from ..i18n import t
from .common import Card, ask, ask_text, button, message

KIND_TITLE = {"BT": "BT (Strip)", "ABF": "ABF (Unit)"}
CH_BG = {"R": "#ffe0e0", "G": "#dcf5dc", "B": "#dde8ff"}


def tg(key, **kw):
    return t("gv." + key, **kw)


def label_of(e):
    """조명/GV 기준 라벨. 예) '1호' -> '1號光源'"""
    name = (re.sub(r"(\d+)\s*호", lambda m: tg("light_n", n=m.group(1)), e.preset_name)
            if e.preset_name else tg("light_n", n=e.light_no))
    return f"{name} · {e.ch}" if e.kind == "BT" else name


def fix_desc(e, k):
    kind = core.fix_kind(e, k)
    if kind == "on":
        return f"{k[0]}{k[1:]}° ({tg('rt_is_off')})"
    val = e.rows_of(k)[0].value
    return f"{k[0]}{k[1:]}° ({val}, {tg('rt_not_spec')})" if kind == "off" else f"{k[0]}{k[1:]}° ({val})"


def fix_after(e, k, v):
    kind = core.fix_kind(e, k)
    if kind == "off" and v == 0:
        return f" ({tg('rt_turn_off')})"
    return f" ({tg('rt_turn_on')})" if kind == "on" else ""


def err_text(ex):
    return tg(ex.key, **ex.params) if isinstance(ex, core.SpecFileError) else str(ex)


def small_input(text="", width=80, center=True):
    e = QLineEdit(text)
    e.setFixedWidth(width)
    if center:
        e.setAlignment(Qt.AlignCenter)
    return e


# ---------------------------------------------------------------- 항목 추가/수정 창
class ItemDialog(QDialog):
    """result = {"name", "preset", "file", "custom"(기본 규격과 다를 때만)}"""

    def __init__(self, parent, kind, presets, editable, item=None):
        super().__init__(parent)
        self.kind, self.presets, self.editable = kind, presets, editable
        self.setWindowTitle(tg("add_title", kind=kind) if item is None else tg("add_edit_title", kind=kind))
        self.resize(1100, 760)
        self.result_item = None
        self.keys = [k for k, v in presets.items() if v.get("kind") == kind]
        lay = QVBoxLayout(self)
        g = QGridLayout()
        self.name = QLineEdit(item["name"] if item else "")
        self.combo = QComboBox()
        for k in self.keys:
            self.combo.addItem(presets[k]["label"], k)
        base_key = item["preset"] if item and item["preset"] in self.keys else (self.keys[0] if self.keys else "")
        if base_key:
            self.combo.setCurrentIndex(self.keys.index(base_key))
        self.file = QLineEdit(item.get("file", "") if item else "")
        for r, (txt, w) in enumerate(((tg("add_name"), self.name), (tg("add_tpl"), self.combo), (tg("add_file"), self.file))):
            g.addWidget(QLabel(txt), r, 0)
            g.addWidget(w, r, 1)
        lay.addLayout(g)
        hint = QLabel(tg("add_spec_hint") if editable else tg("add_spec_locked"))
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#9a5200;")
        lay.addWidget(hint)
        ex = QLabel(tg("cu_ratio_ex") + "     " + tg("cu_target_ex"))
        ex.setObjectName("muted")
        ex.setWordWrap(True)
        lay.addWidget(ex)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        lay.addWidget(self.scroll, 1)
        bar = QHBoxLayout()
        bar.addStretch(1)
        bar.addWidget(button(t("cancel"), slot=self.reject))
        bar.addWidget(button(tg("add_btn") if item is None else t("ok"), "primary", self.ok))
        lay.addLayout(bar)
        self.fields = {}
        start = (item or {}).get("custom")
        self.load_spec(start or (presets[base_key] if base_key else {}))
        self.combo.currentIndexChanged.connect(lambda _i: self.load_spec(self.presets[self.combo.currentData()]))

    def load_spec(self, spec):
        body = QWidget()
        g = QGridLayout(body)
        g.setColumnStretch(3, 1)
        self.fields = {}
        abf = self.kind == "ABF"
        r = 0
        for no, gi, grp in core.editable_groups(spec):
            light = spec["lights"][no]
            name = re.sub(r"(\d+)\s*호", lambda m: tg("light_n", n=m.group(1)), light["name"])
            if not abf:
                name += f" · {grp.get('gv_channel', grp['id'])}"
            tx = core.group_texts(grp, self.kind)
            nl = QLabel(name)
            nl.setStyleSheet("font-weight:bold;")
            g.addWidget(nl, r, 0, Qt.AlignTop)
            g.addWidget(QLabel(tg("cu_ratio")), r, 1)
            ratio = QLineEdit(tx["ratio"])
            ratio.setEnabled(self.editable)
            ratio.setMinimumWidth(320)
            g.addWidget(ratio, r + 1, 1, Qt.AlignTop)
            g.addWidget(QLabel(tg("cu_target")), r, 2)
            tvars = {}
            for j, (c, txt) in enumerate(tx["targets"].items()):
                cell = QWidget()
                h = QHBoxLayout(cell)
                h.setContentsMargins(0, 0, 0, 0)
                if abf:
                    cl = QLabel(c)
                    cl.setFixedWidth(34)
                    cl.setAlignment(Qt.AlignCenter)
                    cl.setStyleSheet("background:%s; border-radius:6px;" % CH_BG.get(c, "#eee"))
                    h.addWidget(cl)
                e = QLineEdit(txt)
                e.setEnabled(self.editable)
                e.setMinimumWidth(320)
                h.addWidget(e)
                tvars[c] = e
                g.addWidget(cell, r + 1 + j, 2)
            self.fields[(no, gi)] = {"ratio": ratio, "targets": tvars}
            r += 1 + max(1, len(tvars))
            line = QFrame()
            line.setFrameShape(QFrame.HLine)
            line.setStyleSheet("color:#e5e7eb;")
            g.addWidget(line, r, 0, 1, 4)
            r += 1
        g.setRowStretch(r, 1)
        self.scroll.setWidget(body)

    def ok(self):
        name = self.name.text().strip()
        if not name or not self.keys:
            return
        key = self.combo.currentData()
        base = self.presets[key]
        edits = {k: {"ratio": f["ratio"].text(), "targets": {c: e.text() for c, e in f["targets"].items()}}
                 for k, f in self.fields.items()}
        try:
            custom = core.custom_preset(base, name, edits) if self.editable else None
        except core.PresetEditError as ex:
            message(self, "error", tg("cu_err_title"), tg(ex.key, **ex.params))
            return
        res = {"name": name, "preset": key, "file": self.file.text().strip()}
        if custom is not None and custom["lights"] != base["lights"]:
            res["custom"] = custom
        self.result_item = res
        self.accept()


# ---------------------------------------------------------------- GV 탭
class GvPage(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.shared = main.shared
        self.cfg = self.shared.cfg          # GV 설정 = 공유 설정 저장소
        self.presets = core.load_presets()
        self.cfg.setdefault("targets", {})
        self.cfg.setdefault("files", {})
        self.cfg.setdefault("item_list", {k: [{"name": p["label"], "preset": key, "file": ""}
                                              for key, p in self.presets.items() if p.get("kind") == k]
                                          for k in ("BT", "ABF")})
        self.unlocked = False
        self.exponents = {}
        self.ctx = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        lay.addWidget(self.stack)
        self.show_main()

    # ---------------------------------------------------------------- 공통
    def load_exponents(self):
        self.exponents = {}
        for k, v in self.cfg.get("exponents", {}).items():
            try:
                kind, page, color = k.split("|")
                self.exponents[(kind, int(page), color)] = float(v)
            except ValueError:
                continue

    def persist(self, sync=True):
        if hasattr(self, "model"):
            self.cfg["last_model"] = self.model.text().strip()
        if hasattr(self, "default_target"):
            self.cfg["default_target"] = self.default_target.value()
        self.cfg.setdefault("base_dir", core.BASE_DIR)
        if sync:
            self.shared.save_and_sync()
            self.main.update_sync_label()
        else:
            self.shared.save()
        self.load_exponents()

    def ask_unlock(self):
        if self.unlocked:
            return True
        pw = ask_text(self, tg("pw_title"), t("pw_prompt"), secret=True)
        if pw is None:
            return False
        if not self.shared.verify_password(pw):
            message(self, "error", tg("pw_title"), t("pw_wrong"))
            return False
        self.unlocked = True
        return True

    def set_page(self, w):
        old = self.stack.currentWidget()
        self.stack.addWidget(w)
        self.stack.setCurrentWidget(w)
        if old is not None:
            self.stack.removeWidget(old)
            old.deleteLater()

    # ---------------------------------------------------------------- 1. 메인
    def on_main_page(self):
        return not isinstance(self.stack.currentWidget(), TablePage)

    def show_main(self, sync=True):
        if hasattr(self, "model") and self.on_main_page():
            try:
                self.cfg["last_model"] = self.model.text().strip()   # 입력 중이던 모델명 유지
            except RuntimeError:
                pass
        self.unlocked = False
        if sync:
            self.shared.sync()           # 다른 PC 에서 추가/수정한 항목을 받아온다
        self.main.update_sync_label() if hasattr(self.main, "sync_lbl") else None
        self.load_exponents()
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        c1 = Card()
        g = QGridLayout()
        self.model = QLineEdit(self.cfg.get("last_model", ""))
        self.model.setPlaceholderText(tg("model_example").strip("()（）"))
        g.addWidget(QLabel(tg("model_name")), 0, 0)
        g.addWidget(self.model, 0, 1)
        g.addWidget(QLabel(tg("base_path")), 1, 0)
        base = QLineEdit(self.cfg.get("base_dir", core.BASE_DIR))
        base.setReadOnly(True)
        base.setStyleSheet("color:#6b7280;")
        g.addWidget(base, 1, 1)
        g.addWidget(QLabel(tg("default_target")), 2, 0)
        h = QHBoxLayout()
        self.default_target = QSpinBox()
        self.default_target.setRange(0, 255)
        self.default_target.setValue(int(self.cfg.get("default_target", core.DEFAULT_TARGET)))
        self.default_target.setEnabled(False)
        self.default_target.setMinimumWidth(110)
        h.addWidget(self.default_target)
        unlock = button(tg("unlock_target"))

        def do_unlock():
            if self.ask_unlock():
                self.default_target.setEnabled(True)
                unlock.setEnabled(False)
        unlock.clicked.connect(do_unlock)
        self.default_target.valueChanged.connect(lambda _v: self.persist(sync=False))
        h.addWidget(unlock)
        h.addStretch(1)
        g.addLayout(h, 2, 1)
        g.setColumnStretch(1, 1)
        c1.lay.addLayout(g)
        lay.addWidget(c1)

        c2 = Card()
        tabs = QTabWidget()
        for kind in ("BT", "ABF"):
            tabs.addTab(self.build_kind_tab(kind), " %s " % KIND_TITLE[kind])
        c2.lay.addWidget(tabs)
        lay.addWidget(c2, 1)
        self.set_page(page)
        self.model.setFocus()

    def build_kind_tab(self, kind):
        tab = QWidget()
        v = QVBoxLayout(tab)
        bar = QHBoxLayout()
        lb = QListWidget()
        for it in self.cfg["item_list"].get(kind, []):
            lb.addItem(it["name"])
        bar.addWidget(button("＋", slot=lambda: self.add_item(kind, lb)))
        bar.addWidget(button("−", slot=lambda: self.remove_item(kind, lb)))
        bar.addWidget(button("✎", slot=lambda: self.edit_item(kind, lb)))
        hint = QLabel(tg("hint_open"))
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        bar.addWidget(hint, 1)
        bar.addWidget(button("▶", "primary", lambda: self.open_item(kind, lb)))
        v.addLayout(bar)
        lb.itemDoubleClicked.connect(lambda _i: self.open_item(kind, lb))
        lb.itemActivated.connect(lambda _i: self.open_item(kind, lb))
        v.addWidget(lb, 1)
        return tab

    def forget_saved(self, kind, name):
        for k in [k for k in self.cfg["targets"] if f"|{kind}|{name}|" in k]:
            del self.cfg["targets"][k]

    def ask_item(self, kind, item=None):
        prev = self.unlocked
        editable = self.unlocked or self.ask_unlock()
        self.unlocked = prev
        d = ItemDialog(self, kind, self.presets, editable, item)
        return d.result_item if d.exec() else None

    def add_item(self, kind, lb):
        res = self.ask_item(kind)
        if not res:
            return
        if any(i["name"] == res["name"] for i in self.cfg["item_list"][kind]):
            message(self, "info", tg("add_title", kind=kind), tg("item_dup"))
            return
        self.forget_saved(kind, res["name"])
        self.cfg["item_list"][kind].append(res)
        lb.addItem(res["name"])
        logger.log("GV_ITEM_ADD", "%s %s (%s)" % (kind, res["name"], res["preset"]))
        self.persist()

    def edit_item(self, kind, lb):
        idx = lb.currentRow()
        if idx < 0:
            return
        old = self.cfg["item_list"][kind][idx]
        res = self.ask_item(kind, old)
        if not res:
            return
        if any(i["name"] == res["name"] for j, i in enumerate(self.cfg["item_list"][kind]) if j != idx):
            message(self, "info", tg("add_edit_title", kind=kind), tg("item_dup"))
            return
        self.forget_saved(kind, old["name"])
        self.forget_saved(kind, res["name"])
        self.cfg["item_list"][kind][idx] = res
        lb.item(idx).setText(res["name"])
        logger.log("GV_ITEM_EDIT", "%s %s -> %s" % (kind, old["name"], res["name"]))
        self.persist()

    def remove_item(self, kind, lb):
        idx = lb.currentRow()
        if idx < 0:
            return
        name = lb.item(idx).text()
        if ask(self, tg("item_del_title"), tg("item_del_ask", name=name), kind="warn"):
            del self.cfg["item_list"][kind][idx]
            lb.takeItem(idx)
            logger.log("GV_ITEM_DELETE", "%s %s" % (kind, name))
            self.persist()

    def resolve_file(self, kind, model, item, preset):
        mdir = os.path.join(self.cfg.get("base_dir", core.BASE_DIR), model)
        mkey = f"{model}|{kind}|{item['name']}"
        saved = self.cfg["files"].get(mkey)
        if saved and os.path.isfile(saved):
            return saved
        names = [item["file"]] if item.get("file") else list(preset.get("aliases", [])) + [item["name"]]
        try:
            path = core.find_item_file(mdir, names)
        except FileNotFoundError as ex:
            if not os.path.isdir(mdir):
                raise
            try:
                path = core.find_kind_file(mdir, kind)
                self.cfg["files"][mkey] = path
                return path
            except FileNotFoundError:
                pass
            message(self, "info", tg("pick_file_title"), tg("pick_file_msg", err=err_text(ex)))
            path, _ = QFileDialog.getOpenFileName(self, tg("pick_file_title"), mdir, "XML (*.xml);;%s (*.*)" % tg("all_files"))
            if not path:
                return None
            path = os.path.normpath(path)
        self.cfg["files"][mkey] = path
        return path

    def open_item(self, kind, lb):
        model = self.model.text().strip()
        if not model:
            message(self, "warn", tg("model_name"), tg("model_missing"))
            return
        idx = lb.currentRow()
        if idx < 0:
            return
        item = self.cfg["item_list"][kind][idx]
        preset = item.get("custom") or self.presets.get(item["preset"], {})
        try:
            path = self.resolve_file(kind, model, item, preset)
            if not path:
                return
            parsed = core.parse_file(path)
        except (OSError, ValueError) as ex:
            message(self, "error", tg("load_fail"), err_text(ex))
            return
        self.ctx = {"kind": kind, "item": item, "model": model, "preset": preset}
        self.enter_table(parsed, popups=True)

    def enter_table(self, parsed, carry=None, popups=True):
        c = self.ctx
        kind, item, model = c["kind"], c["item"], c["model"]
        prefix = f"{model}|{kind}|{item['name']}|"
        saved = {k[len(prefix):]: v for k, v in self.cfg["targets"].items() if k.startswith(prefix)}
        entries = core.build_entries(kind, parsed, c["preset"], saved, int(self.cfg.get("default_target", core.DEFAULT_TARGET)))
        if not entries:
            message(self, "info", tg("no_items_title"), tg("no_channels"))
            return
        for e in entries:
            rec = core.tuning_state(self.cfg, prefix + e.key)
            if rec:
                e.attempt, e.prev_gv, e.prev_param = int(rec["n"]) + 1, rec.get("prev_gv"), rec.get("prev_param")
        self.persist()
        if popups:
            bad = [(e, k, v) for e in entries for k, v in e.mismatches().items()]
            if bad:
                lines = "\n".join(f"  · {label_of(e)}  {k[0]}{k[1:]}°: {' / '.join(str(x) for x in v)}" for e, k, v in bad)
                message(self, "warn", tg("mm_title"), tg("mm_msg", n=len(bad), lines=lines))
            rat = [(e, k, v) for e in entries for k, v in e.ratio_suggestions().items()]
            if rat:
                lines = "\n".join(f"  · {label_of(e)}  {fix_desc(e, k)} → {v}{fix_after(e, k, v)}" for e, k, v in rat)
                message(self, "warn", tg("rt_title"), tg("rt_msg", n=len(rat), lines=lines))
        self.set_page(TablePage(self, parsed, entries, prefix, carry))

    # ---------------------------------------------------------------- 저장 (표 화면에서 호출)
    def save(self, page):
        parsed, entries, prefix, fix_vars = page.parsed, page.entries, page.prefix, page.fix_vars
        fixes = {}
        for (idx, k), ed in fix_vars.items():
            txt = ed.text().strip()
            if not txt:
                continue
            try:
                val = int(txt)
                if not 0 <= val <= core.MAX_VALUE:
                    raise ValueError
            except ValueError:
                message(self, "error", tg("input_err"), tg("err_range", max=core.MAX_VALUE, label=label_of(entries[idx]),
                                                          key=f"{k[0]}{k[1:]}°"))
                return
            fixes.setdefault(idx, {})[k] = val
        unresolved = [(e, k) for i, e in enumerate(entries) for k in e.mismatches() if k not in fixes.get(i, {})]
        for e in entries:
            if e.channels:
                for c, cs in e.channels.items():
                    self.cfg["targets"][f"{prefix}{e.key}|{c}"] = cs["target"]
            else:
                self.cfg["targets"][prefix + e.key] = e.target
        pending = [e for i, e in enumerate(entries) if i not in fixes and not e.ok and e.cur_gv is not None and not e.mismatches()]
        blank = [e for i, e in enumerate(entries) if i not in fixes and not e.ok and e.cur_gv is None and not e.mismatches()]
        skipped = [e for i, e in enumerate(entries) if (i in fixes or e.mismatches()) and not e.ok and e.cur_gv is not None]
        backup, align = page.chk_backup.isChecked(), page.chk_align.isChecked()
        self.cfg["backup"], self.cfg["align_ratio"] = backup, align
        if not pending and not fixes:
            if unresolved:
                message(self, "warn", tg("save_title"), tg("need_fix_values"))
                return
            self.log_round(entries, fixes, prefix, parsed, align)
            if not ask(self, tg("save_title"), tg("nothing_to_fix")):
                return
            self.persist()
            self.show_main()
            return
        msg = ""
        if fixes:
            msg += tg("msg_fixes", n=sum(len(v) for v in fixes.values()))
        if pending:
            msg += tg("msg_pending", n=len(pending))
        if blank:
            msg += tg("msg_blank", n=len(blank))
        if unresolved:
            msg += tg("msg_unresolved", n=len(unresolved))
        if skipped:
            msg += tg("msg_skipped", n=len(skipped))
        core.apply_corrections([e for i, e in enumerate(entries) if i not in fixes], self.exponents, align)
        for idx, fx in fixes.items():
            core.apply_fixes(entries[idx], fx)
        msg += tg("msg_backup", yn=tg("backup_yes") if backup else tg("backup_no"))
        if not ask(self, tg("confirm_title"), msg):
            for r in parsed.rows:
                r.new_value = None
            return
        try:
            bak = core.save_file(parsed, backup)
        except OSError as ex:
            logger.log("GV_SAVE", "실패 %s: %s" % (parsed.path, ex))
            message(self, "error", tg("save_fail"), str(ex))
            return
        log = self.log_round(entries, fixes, prefix, parsed, align)
        changed = ["%s %s: %s -> %s" % (label_of(e), r.key, r.value, r.new_value)
                   for e in entries for r in e.rows if r.new_value is not None and r.new_value != r.value]
        logger.log("GV_SAVE", "%s / %s | %s | 백업: %s" % (self.ctx["model"], self.ctx["item"]["name"], parsed.path, bak or "-"),
                   changed)
        self.persist()
        message(self, "ok", tg("save_title"), tg("save_done") + (tg("save_done_bak", bak=bak) if bak else "") +
                (tg("save_done_log", log=log) if log else ""))
        carry = {e.key: {"gv": "" if e.cur_gv is None else f"{e.cur_gv:g}", "manual": e.manual_ok}
                 for i, e in enumerate(entries) if i not in fixes and e.ok}
        try:
            fresh = core.parse_file(parsed.path)
        except (OSError, ValueError) as ex:
            message(self, "error", tg("load_fail"), err_text(ex))
            self.show_main()
            return
        self.enter_table(fresh, carry, popups=False)

    def log_round(self, entries, fixes, prefix, parsed, align):
        c = self.ctx
        meta = {"model": c["model"], "item": c["item"]["name"], "file": os.path.basename(parsed.path)}
        rows, now = [], datetime.now().isoformat(timespec="seconds")
        self.cfg.setdefault("tuning", {})
        for i, e in enumerate(entries):
            moved = any(r.new_value is not None and r.new_value != r.value for r in e.rows)
            if e.ok_logged and i not in fixes:
                continue
            if i in fixes:
                action = "fix"
            elif e.cur_gv is not None and core.is_ok(e.cur_gv, e.target):
                action = "ok"
            elif e.manual_ok:
                action = "ok_manual"
            elif e.cur_gv is not None:
                action = "correct" if moved else "no_change"
            else:
                continue
            rows.append(core.build_log_row(e, action, meta, self.exponents, align))
            key = prefix + e.key
            if action in ("ok", "ok_manual"):
                self.cfg["tuning"].pop(key, None)
            elif action in ("correct", "no_change"):
                self.cfg["tuning"][key] = {"n": e.attempt, "prev_gv": e.cur_gv, "prev_param": core.anchor_row(e).value, "t": now}
        path = core.append_log(rows)
        return str(path) if path else ""


# ---------------------------------------------------------------- 2. 파라미터/GV 표
class TablePage(QWidget):
    def __init__(self, gv, parsed, entries, prefix, carry=None):
        super().__init__()
        self.gv, self.parsed, self.entries, self.prefix = gv, parsed, entries, prefix
        gv.unlocked = False
        self.st, self.order, self.fix_vars, self.lock_widgets, self.side = [], [], {}, [], []
        cfg = gv.cfg
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        head = QHBoxLayout()
        head.addWidget(button(tg("back_btn"), slot=gv.show_main))
        title = QLabel(tg("table_title", model=gv.ctx["model"], name=gv.ctx["item"]["name"],
                          file=os.path.basename(parsed.path), tol=core.TOLERANCE))
        title.setStyleSheet("font-weight:bold;")
        title.setWordWrap(True)
        head.addWidget(title, 1)
        self.lock_btn = button(tg("unlock_target"), slot=self.toggle_lock)
        head.addWidget(self.lock_btn)
        lay.addLayout(head)

        card = Card()
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.NoFrame)
        body = QWidget()
        self.grid = QGridLayout(body)
        self.grid.setHorizontalSpacing(12)
        self.grid.setVerticalSpacing(6)
        self.scroll.setWidget(body)
        card.lay.addWidget(self.scroll)
        lay.addWidget(card, 1)

        for c, key in enumerate(["c_light", "c_param", "c_ratio", "c_material", "c_target", "c_cur", "c_result"]):
            h = QLabel(tg(key))
            h.setStyleSheet("font-weight:bold; color:#374151;")
            self.grid.addWidget(h, 0, c)
        self.grid.setColumnStretch(1, 1)
        self.build_rows()

        foot = QHBoxLayout()
        self.chk_backup = QCheckBox(tg("chk_backup"))
        self.chk_backup.setChecked(bool(cfg.get("backup", True)))
        self.chk_align = QCheckBox(tg("chk_align"))
        self.chk_align.setChecked(bool(cfg.get("align_ratio", True)))
        foot.addWidget(self.chk_backup)
        foot.addWidget(self.chk_align)
        foot.addStretch(1)
        save = button(tg("btn_save"), "primary", lambda: gv.save(self))
        save.setMinimumHeight(48)
        foot.addWidget(save)
        lay.addLayout(foot)

        self.apply_lock()
        for i, e in enumerate(entries):
            cv = (carry or {}).get(e.key)
            if cv:
                self.st[i]["g"]["G" if e.channels else None].setText(cv["gv"])
                e.manual_ok = cv["manual"]
                e.ok_logged = True
                self.paint(i)
        todo = [(i, ch) for i, ch in self.order if not self.st[i]["e"].ok]
        first = (todo or self.order or [None])[0]
        if first:
            self.st[first[0]]["ent"][first[1]].setFocus()

    # ---------- 판정 표시
    @staticmethod
    def num(edit):
        try:
            v = float(edit.text())
            return v if v > 0 else None
        except ValueError:
            return None

    def paint(self, i):
        d = self.st[i]
        e = d["e"]
        for ch, lbl in d["lbl"].items():
            if e.channels:
                c = e.channels[ch]
                ref = ch != "G"
                if ref and not c["input"]:
                    lbl.setText(tg("st_noinput"))
                    lbl.setStyleSheet("color:#9ca3af;")
                    continue
                cur, tgt = c["cur_gv"], c["target"]
            else:
                ref, cur, tgt = False, e.cur_gv, e.target
            if (not ref and e.manual_ok) or (cur is not None and core.is_ok(cur, tgt)):
                lbl.setText(tg("st_ok_ref" if ref else "st_ok"))
                lbl.setStyleSheet("color:white; background:#1e9e4a; border-radius:8px; padding:4px 10px; font-weight:bold;"
                                  if not ref else "color:#0a7a0a; font-weight:bold;")
            elif cur is not None:
                lbl.setText(tg("st_fix_ref" if ref else "st_fix", d=cur - tgt))
                lbl.setStyleSheet("color:white; background:#d62828; border-radius:8px; padding:4px 10px; font-weight:bold;"
                                  if not ref else "color:#a05000;")
            else:
                lbl.setText(tg("st_blank"))
                lbl.setStyleSheet("color:#9ca3af;")

    def apply_lock(self):
        for w, on in self.lock_widgets:
            w.setEnabled(self.gv.unlocked and on)
        for i, ch in self.side:
            e = self.st[i]["e"]
            e.channels[ch]["input"] = self.gv.unlocked
            if not self.gv.unlocked:
                self.st[i]["g"][ch].setText("")
            self.paint(i)
        self.lock_btn.setText(tg("unlocked_target") if self.gv.unlocked else tg("unlock_target"))

    def toggle_lock(self):
        if self.gv.unlocked:
            self.gv.unlocked = False
        elif not self.gv.ask_unlock():
            return
        self.apply_lock()

    def refresh(self, i, ch, from_gv=False):
        d = self.st[i]
        e = d["e"]
        if from_gv and ch in (None, "G"):
            e.manual_ok = False
            e.ok_logged = False
        if e.channels:
            v = self.num(d["t"][ch])
            if v:
                e.set_channel_target(ch, v)
            e.set_channel_gv(ch, self.num(d["g"][ch]))
        else:
            try:
                e.target = float(d["t"][None].text())
            except ValueError:
                pass
            txt = d["g"][None].text().strip()
            try:
                e.cur_gv = float(txt) if txt else None
            except ValueError:
                e.cur_gv = None
        self.paint(i)

    def on_gv(self, i, ch):
        self.refresh(i, ch, from_gv=True)
        if (i, ch) not in self.order:
            return
        e = self.st[i]["e"]
        cur, tgt = (e.channels[ch]["cur_gv"], e.channels[ch]["target"]) if e.channels else (e.cur_gv, e.target)
        if cur is not None and core.is_ok(cur, tgt):
            pos = self.order.index((i, ch))
            if pos + 1 < len(self.order):        # 자동 OK -> 다음 입력칸
                ni, nch = self.order[pos + 1]
                nxt = self.st[ni]["ent"][nch]
                nxt.setFocus()
                nxt.selectAll()
                self.scroll.ensureWidgetVisible(nxt, 50, 120)

    def manual_ok(self, i):
        self.st[i]["e"].manual_ok = not self.st[i]["e"].manual_ok
        self.paint(i)

    def pick_material(self, i):
        d = self.st[i]
        d["e"].set_material(d["mat"].currentText())
        for ch, ed in d["t"].items():
            ed.setText(str(int(d["e"].channels[ch]["target"] if d["e"].channels else d["e"].target)))

    # ---------- 표 만들기
    def build_rows(self):
        g = self.grid
        r = 1
        for i, e in enumerate(self.entries):
            ch_list = list(e.channels) if e.channels else [None]
            d = {"e": e, "t": {}, "g": {}, "lbl": {}, "ent": {}, "mat": None, "row": r}
            self.st.append(d)
            match = e.ratio_matches()
            ratio_txt = e.ratio_text() + ("" if match is None else (" ✓" if match else " ⚠"))
            parts = [tg("off_flag")] if e.disabled else []
            if e.attempt > 1:
                parts.append(tg("attempt_tag", n=e.attempt) +
                             (f" · {tg('prev_gv_tag', gv=f'{e.prev_gv:g}')}" if e.prev_gv is not None else ""))
            note = "".join("\n" + x for x in parts)
            for ch in ch_list:
                txt = label_of(e) + (f" · {ch}" if ch and e.kind == "ABF" else "")
                lab = QLabel(txt + (note if ch in (None, "G") else ""))
                if ch is not None:
                    lab.setStyleSheet("background:%s; border-radius:6px; padding:4px 8px;" % CH_BG[ch])
                g.addWidget(lab, r, 0)
                pl = QLabel(e.param_text())
                pl.setWordWrap(True)
                g.addWidget(pl, r, 1)
                rl = QLabel(ratio_txt)
                if match is False:
                    rl.setStyleSheet("color:#c07000; font-weight:bold;")
                g.addWidget(rl, r, 2)
                if len(e.targets) > 1 and ch in (None, "G"):
                    cb = QComboBox()
                    cb.addItems(list(e.targets))
                    cb.setCurrentText(e.material)
                    cb.currentIndexChanged.connect(lambda _x, k=i: self.pick_material(k))
                    self.lock_widgets.append((cb, True))
                    d["mat"] = cb
                    g.addWidget(cb, r, 3)
                else:
                    g.addWidget(QLabel(e.material or "-"), r, 3)
                tv = small_input(str(int(e.channels[ch]["target"] if ch else e.target)))
                self.lock_widgets.append((tv, True))
                g.addWidget(tv, r, 4)
                drives = ch in (None, "G")
                ge = small_input("", 90)
                ge.setStyleSheet("background:#fffbe6; font-weight:bold;" if drives else "")
                g.addWidget(ge, r, 5)
                lbl = QLabel(tg("st_blank"))
                lbl.setMinimumWidth(150)
                g.addWidget(lbl, r, 6)
                d["t"][ch], d["g"][ch], d["lbl"][ch], d["ent"][ch] = tv, ge, lbl, ge
                if drives:
                    self.order.append((i, ch))
                    if ch == "G":
                        g.addWidget(button("OK", slot=lambda _=False, k=i: self.manual_ok(k)), r, 7)
                else:
                    ge.setEnabled(False)
                    self.lock_widgets.append((ge, True))
                    self.side.append((i, ch))
                ge.textChanged.connect(lambda _t, k=i, c=ch: self.on_gv(k, c))
                tv.textChanged.connect(lambda _t, k=i, c=ch: self.refresh(k, c))
                r += 1
            if ch_list == [None]:
                g.addWidget(button("OK", slot=lambda _=False, k=i: self.manual_ok(k)), d["row"], 7)
            self.paint(i)
            bad = e.mismatches()
            if bad:      # 좌/우 값이 다른 항목: 줄 바로 아래 빨간 입력칸
                box = self.flag_row("#ffe3e3", "#c00000", tg("mm_flag"))
                for k, vals in bad.items():
                    ed = small_input("", 80)
                    self.fix_vars[(i, k)] = ed
                    box.layout().addWidget(QLabel(f"  {k[0]}{k[1:]}° ({'/'.join(str(x) for x in vals)}) →"))
                    box.layout().addWidget(ed)
                box.layout().addStretch(1)
                g.addWidget(box, r, 0, 1, 8)
                r += 1
            sug = e.ratio_suggestions()
            if sug:      # 비율이 규격과 다름: 권장값을 채운 노란 입력칸
                box = self.flag_row("#fff1c9", "#9a5200", tg("rt_flag", ratio=e.ratio_text()))
                for k, want in sug.items():
                    ed = small_input(str(want), 80)
                    self.fix_vars[(i, k)] = ed
                    box.layout().addWidget(QLabel(f"  {fix_desc(e, k)} →"))
                    box.layout().addWidget(ed)
                if e.extra_keys():
                    box.layout().addWidget(QLabel(tg("rt_hint_off")))
                box.layout().addStretch(1)
                g.addWidget(box, r, 0, 1, 8)
                r += 1
            line = QFrame()
            line.setFrameShape(QFrame.HLine)
            line.setStyleSheet("color:#eef0f3;")
            g.addWidget(line, r, 0, 1, 8)
            r += 1
        g.setRowStretch(r, 1)

    @staticmethod
    def flag_row(bg, fg, title):
        box = QFrame()
        box.setStyleSheet("QFrame { background:%s; border-radius:8px; } QLabel { color:%s; background:transparent; }" % (bg, fg))
        h = QHBoxLayout(box)
        h.setContentsMargins(10, 4, 10, 4)
        tl = QLabel(title)
        tl.setStyleSheet("font-weight:bold;")
        tl.setWordWrap(True)
        h.addWidget(tl)
        return box
