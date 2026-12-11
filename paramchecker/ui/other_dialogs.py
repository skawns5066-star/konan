"""설정 / 비밀번호 변경 / 백업 복원 / 공유 동기화 / 업데이트 안내 / 과검 발생 화면."""
import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView,
                               QLabel, QLineEdit, QListWidget, QPlainTextEdit, QSplitter, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from .. import compare as C
from .. import config, fixer, logger, samples, sync
from ..i18n import t
from .common import Card, ask, button, message, require_password
from .results import ResultPanel


# ---------------------------------------------------------------- 설정
class SettingsDialog(QDialog):
    def __init__(self, parent, cfg, shared=None):
        super().__init__(parent)
        self.cfg = cfg
        self.shared = shared
        self.main = parent
        self.setWindowTitle(t("settings_title"))
        self.resize(1000, 820)
        lay = QVBoxLayout(self)
        if shared is not None:      # 창 크기: 13대 PC 공통 (공유 폴더로 동기화)
            win = Card(t("win_title"))
            cur = shared.window()
            h = QHBoxLayout()
            self.win_w, self.win_h = QSpinBox(), QSpinBox()
            for sp, v in ((self.win_w, cur["w"]), (self.win_h, cur["h"])):
                sp.setRange(0, 7680)
                sp.setSingleStep(10)
                sp.setValue(v)
                sp.setMinimumWidth(120)
            h.addWidget(QLabel(t("win_w")))
            h.addWidget(self.win_w)
            h.addWidget(QLabel(t("win_h")))
            h.addWidget(self.win_h)
            h.addWidget(button(t("win_take"), slot=self._take_size))
            h.addStretch(1)
            win.lay.addLayout(h)
            self.win_lock = QCheckBox(t("win_lock"))
            self.win_lock.setChecked(cur["locked"])
            win.lay.addWidget(self.win_lock)
            hint = QLabel(t("win_hint"))
            hint.setObjectName("muted")
            hint.setWordWrap(True)
            win.lay.addWidget(hint)
            lay.addWidget(win)
        form = QFormLayout()
        self.root = QLineEdit(cfg.get("inspect_root", ""))
        self.upd = QLineEdit(cfg.get("update_dir", ""))
        self.bak = QLineEdit(cfg.get("backup_dir", ""))
        for label, e in ((t("inspect_root_label"), self.root), (t("update_dir_label"), self.upd),
                         (t("backup_dir_label"), self.bak)):
            w = QWidget()
            h = QHBoxLayout(w)
            h.setContentsMargins(0, 0, 0, 0)
            h.addWidget(e, 1)
            h.addWidget(button(t("browse"), slot=lambda _=False, x=e: self._browse(x)))
            form.addRow(label, w)
        lay.addLayout(form)
        lay.addWidget(QLabel(t("ip_map_label")))
        self.ip = QTableWidget(0, 4)
        self.ip.setHorizontalHeaderLabels(["IP", "Line", "TOP/BOTTOM", "No."])
        self.ip.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.ip.verticalHeader().setVisible(False)
        for e in cfg.get("ip_map", []):
            self._add_ip(e)
        lay.addWidget(self.ip, 1)
        h = QHBoxLayout()
        h.addWidget(button(t("add_row"), slot=lambda: self._add_ip({})))
        h.addWidget(button(t("del_row"), slot=lambda: self.ip.removeRow(self.ip.currentRow())))
        h.addStretch(1)
        lay.addLayout(h)
        lay.addWidget(QLabel(t("restart_keys_label")))
        self.keys = QPlainTextEdit(", ".join(str(k) for k in cfg.get("restart_param_keys", [])))
        self.keys.setMaximumHeight(110)
        lay.addWidget(self.keys)
        bar = QHBoxLayout()
        bar.addStretch(1)
        bar.addWidget(button(t("cancel"), slot=self.reject))
        bar.addWidget(button(t("save"), "primary", self.save))
        lay.addLayout(bar)

    def _browse(self, edit):
        p = QFileDialog.getExistingDirectory(self, "", edit.text())
        if p:
            edit.setText(os.path.normpath(p))

    def _add_ip(self, e):
        r = self.ip.rowCount()
        self.ip.insertRow(r)
        self.ip.setItem(r, 0, QTableWidgetItem(str(e.get("ip", ""))))
        self.ip.setItem(r, 1, QTableWidgetItem(str(e.get("line", ""))))
        cb = QComboBox()
        cb.addItems(["TOP", "BOTTOM"])
        cb.setCurrentText(str(e.get("side", "TOP")).upper())
        self.ip.setCellWidget(r, 2, cb)
        self.ip.setItem(r, 3, QTableWidgetItem(str(e.get("index", ""))))

    def _take_size(self):
        sz = self.main.size()
        self.win_w.setValue(sz.width())
        self.win_h.setValue(sz.height())

    def change_pw(self):
        change_password(self, self.cfg)

    def save(self):
        try:
            keys = [int(x) for x in self.keys.toPlainText().replace("\n", ",").split(",") if x.strip()]
        except ValueError:
            message(self, "warn", t("settings_title"), t("settings_bad_keys"))
            return
        ipmap = []
        for r in range(self.ip.rowCount()):
            ip = (self.ip.item(r, 0).text() if self.ip.item(r, 0) else "").strip()
            if not ip:
                continue

            def num(c):
                try:
                    return int(self.ip.item(r, c).text())
                except (AttributeError, ValueError):
                    return 0
            ipmap.append({"ip": ip, "line": num(1), "side": self.ip.cellWidget(r, 2).currentText(),
                          "index": num(3)})
        before = {k: self.cfg.get(k) for k in ("inspect_root", "update_dir", "backup_dir")}
        self.cfg["inspect_root"] = self.root.text().strip()
        self.cfg["update_dir"] = self.upd.text().strip()
        self.cfg["backup_dir"] = self.bak.text().strip()
        self.cfg["ip_map"] = ipmap
        self.cfg["restart_param_keys"] = keys
        config.save(self.cfg)
        if self.shared is not None:
            win = (self.win_w.value(), self.win_h.value(), self.win_lock.isChecked())
            old = self.shared.window()
            if win != (old["w"], old["h"], old["locked"]):
                st = self.shared.set_window(*win)
                logger.log("WINDOW", "창 크기 %dx%d 고정=%s (13대 공통, 동기화: %s)" % (win + (st,)))
        logger.log("SETTINGS", "설정 변경", ["%s: %s -> %s" % (k, before[k], self.cfg.get(k)) for k in before
                                          if before[k] != self.cfg.get(k)] +
                   ["IP 목록 %d개, 재시작 ParamKey %d개" % (len(ipmap), len(keys))])
        message(self, "ok", t("settings_title"), t("settings_saved"))
        self.accept()


def change_password(parent, cfg):
    """관리자 비밀번호 변경. 공유 설정이 있으면 13대 PC 공통으로 바꾼다."""
    from .. import shared as SH
    sh = SH.current()
    d = QDialog(parent)
    d.setWindowTitle(t("change_pw"))
    f = QFormLayout(d)
    cur, new, new2 = QLineEdit(), QLineEdit(), QLineEdit()
    for e in (cur, new, new2):
        e.setEchoMode(QLineEdit.Password)
    f.addRow(t("pw_cur"), cur)
    f.addRow(t("pw_new"), new)
    f.addRow(t("pw_confirm"), new2)
    if sh is not None:
        note = QLabel(t("pwc_shared"))
        note.setObjectName("muted")
        f.addRow(note)
    bar = QHBoxLayout()
    bar.addStretch(1)
    bar.addWidget(button(t("cancel"), slot=d.reject))
    bar.addWidget(button(t("ok"), "primary", d.accept))
    f.addRow(bar)
    if not d.exec():
        return
    if not SH.verify_password(cfg, cur.text()):
        message(parent, "error", t("change_pw"), t("pw_wrong"))
    elif not new.text():
        message(parent, "warn", t("change_pw"), t("pw_empty"))
    elif new.text() != new2.text():
        message(parent, "warn", t("change_pw"), t("pw_mismatch"))
    else:
        if sh is not None:
            st = sh.set_password(new.text())
            logger.log("PASSWORD", "관리자 비밀번호 변경 (13대 공통, 공유 동기화: %s)" % st)
        else:
            config.set_password(cfg, new.text())
            config.save(cfg)
            logger.log("PASSWORD", "관리자 비밀번호 변경")
        message(parent, "ok", t("change_pw"), t("pw_changed"))


# ---------------------------------------------------------------- 결과 안내 (수정/적용/복원 공통)
def error_text(ff):
    return "%s\n    → %s %s" % (ff.path, t(ff.error_code or "err_other"), ff.error_detail or "")


def show_fix_report(parent, report, cfg, title_ok):
    if not report.files:
        return
    if report.all_ok:
        restart = fixer.needs_restart(report, cfg.get("restart_param_keys", []))
        text = t("fix_success", n=len(report.ok_files)) + "\n\n" + \
            ("▶ " + t("msg_restart") if restart else "▶ " + t("msg_revision"))
        message(parent, "ok", title_ok, text, t("backup_at", path=report.backup_dir or "-"))
        return
    details = t("fix_fail") + "\n" + "\n".join(error_text(f) for f in report.failed_files)
    if report.ok_files:
        details += "\n\n" + t("ok_files") + "\n" + "\n".join(f.path for f in report.ok_files)
        restart = fixer.needs_restart(report, cfg.get("restart_param_keys", []))
        details += "\n\n▶ " + (t("msg_restart") if restart else t("msg_revision"))
        message(parent, "error", t("fix_partial_title"),
                t("fix_partial", ok=len(report.ok_files), fail=len(report.failed_files)), details)
    else:
        message(parent, "error", t("fix_fail_title"), t("fix_fail") + "\n" +
                "\n".join(f.path for f in report.failed_files), details)


def log_fix(action, report, head, cfg):
    lines = []
    for f in report.files:
        st = "성공" if f.ok else "실패(%s %s)" % (f.error_code, f.error_detail)
        lines.append("%s [%s] %s - %s" % (f.light, f.mode, f.path, st))
        for i in f.items:
            lines.append("    " + C.describe(i, _ko_tr))
    if report.files:
        restart = fixer.needs_restart(report, cfg.get("restart_param_keys", []))
        lines.append("안내: %s" % ("검사 프로그램 재시작" if restart else "Setting → Revision"))
    result = "성공" if report.all_ok else ("일부 실패" if report.ok_files else "실패")
    logger.log(action, "%s | 결과: %s | 백업: %s" % (head, result, report.backup_dir or "-"), lines)


_KO = {"light_n": "{n}번조명", "current": "현재", "correct_value": "정확한 값", "none_value": "(없음)",
       "diff_missing": "누락", "diff_extra": "추가됨", "diff_file_missing": "파일 없음",
       "diff_file_error": "파일 오류"}


def _ko_tr(key, **kw):
    """로그는 언어와 상관없이 한국어로 남긴다."""
    return _KO.get(key, key).format(**kw)


# ---------------------------------------------------------------- 백업 복원
class RestoreDialog(QDialog):
    def __init__(self, parent, cfg, model_name, model_dir):
        super().__init__(parent)
        self.cfg, self.model_name, self.model_dir = cfg, model_name, model_dir
        self.setWindowTitle(t("restore_title", model=model_name))
        self.resize(900, 600)
        lay = QVBoxLayout(self)
        self.backups = fixer.list_backups(config.backup_root(cfg), model_name)
        sp = QSplitter(Qt.Horizontal)
        self.lst = QListWidget()
        for name, _p, files in self.backups:
            self.lst.addItem("%s  (%d)" % (name, len(files)))
        self.files = QPlainTextEdit()
        self.files.setReadOnly(True)
        sp.addWidget(self.lst)
        sp.addWidget(self.files)
        lay.addWidget(sp, 1)
        if not self.backups:
            lay.addWidget(QLabel(t("restore_none")))
        bar = QHBoxLayout()
        bar.addStretch(1)
        bar.addWidget(button(t("close"), slot=self.reject))
        self.btn = button(t("restore_btn"), "warn", self.restore)
        bar.addWidget(self.btn)
        lay.addLayout(bar)
        self.lst.currentRowChanged.connect(self.show_files)
        if self.backups:
            self.lst.setCurrentRow(0)
        self.btn.setEnabled(bool(self.backups))

    def show_files(self, r):
        if 0 <= r < len(self.backups):
            self.files.setPlainText("\n".join("%s\\%s\\InspectionSpec.xml" % (s, l)
                                              for s, l, _f in self.backups[r][2]))

    def restore(self):
        r = self.lst.currentRow()
        if r < 0:
            return
        name, path, _files = self.backups[r]
        if not ask(self, t("restore_btn"), t("restore_confirm", when=name), kind="warn"):
            return
        rep = fixer.restore_backup(path, self.model_dir, config.backup_root(self.cfg), self.model_name)
        logger.log("RESTORE", "%s <- 백업 %s | %s | 복원 전 백업: %s" % (
            self.model_name, path, "성공" if rep.all_ok else "실패 포함", rep.backup_dir),
            ["%s %s" % (f.path, "성공" if f.ok else "실패 %s %s" % (f.error_code, f.error_detail))
             for f in rep.files])
        if rep.all_ok:
            message(self, "ok", t("restore_btn"), t("restore_done", n=len(rep.files)) + "\n\n▶ " +
                    t("msg_restart"), t("backup_at", path=rep.backup_dir))
            self.accept()
        else:
            show_fix_report(self, rep, self.cfg, t("restore_btn"))


# ---------------------------------------------------------------- 공유 동기화
class SyncDialog(QDialog):
    def __init__(self, parent, changes):
        super().__init__(parent)
        self.changes = changes
        self.setWindowTitle(t("sync_title"))
        self.resize(900, 520)
        lay = QVBoxLayout(self)
        lb = QLabel(t("sync_intro"))
        lb.setWordWrap(True)
        lay.addWidget(lb)
        self.table = QTableWidget(len(changes), 2)
        self.table.setHorizontalHeaderLabels(["", ""])
        self.table.horizontalHeader().setVisible(False)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.combos = []
        for r, ch in enumerate(changes):
            kind = {sync.NEW: t("sync_new"), sync.UPDATE: t("sync_update"),
                    sync.CONFLICT: t("sync_conflict")}[ch.kind]
            it = QTableWidgetItem("%s  [%s]" % (ch.rel.replace("/", " / "), kind))
            it.setFlags(Qt.ItemIsEnabled)
            if ch.kind == sync.CONFLICT:
                it.setForeground(Qt.red)
            self.table.setItem(r, 0, it)
            cb = QComboBox()
            cb.addItem(t("use_share"), True)
            cb.addItem(t("use_local"), False)
            cb.setCurrentIndex(0 if ch.kind != sync.CONFLICT else 1)
            self.table.setCellWidget(r, 1, cb)
            self.combos.append(cb)
        lay.addWidget(self.table, 1)
        bar = QHBoxLayout()
        bar.addStretch(1)
        bar.addWidget(button(t("no"), slot=self.reject))
        bar.addWidget(button(t("yes"), "primary", self.accept))
        lay.addLayout(bar)

    def accept(self):
        for ch, cb in zip(self.changes, self.combos):
            ch.use_share = bool(cb.currentData())
        super().accept()


# ---------------------------------------------------------------- 과검 발생
class RelaxDialog(QDialog):
    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.cfg = main.cfg
        self.check = None
        self.setWindowTitle(t("relax_dialog_title"))
        self.resize(1300, 820)
        lay = QHBoxLayout(self)
        left = Card(t("relax_choose"))
        self.lst = QListWidget()
        left.lay.addWidget(self.lst, 1)
        g = QHBoxLayout()
        for key, fn in (("btn_add", self.add), ("btn_edit", self.edit), ("btn_delete", self.delete),
                        ("btn_rename", self.rename)):
            g.addWidget(button(t(key), slot=fn))
        left.lay.addLayout(g)
        left.lay.addWidget(button(t("btn_upload"), slot=self.upload))
        left.lay.addWidget(button(t("preview_btn"), "primary", self.preview))
        left.setMaximumWidth(480)
        lay.addWidget(left)
        right = Card(t("result_title"))
        self.banner = QLabel("")
        self.banner.setWordWrap(True)
        right.lay.addWidget(self.banner)
        self.panel = ResultPanel("apply_btn", self.cfg.get("result_font_size", 15), value_key="apply_value")
        self.panel.fix_requested.connect(self.apply)
        right.lay.addWidget(self.panel, 1)
        lay.addWidget(right, 1)
        self.reload()
        self.lst.currentRowChanged.connect(lambda _r: self.preview())

    def current(self):
        it = self.lst.currentItem()
        return it.text() if it else None

    def reload(self, select=None):
        self.lst.blockSignals(True)
        self.lst.clear()
        names = samples.list_samples(samples.CAT_RELAX)
        self.lst.addItems(names)
        if names:
            self.lst.setCurrentRow(names.index(select) if select in names else 0)
        self.lst.blockSignals(False)

    def add(self):
        from .sample_dialogs import add_sample
        n = add_sample(self, self.cfg, samples.CAT_RELAX, self.main.side())
        if n:
            self.reload(n)

    def edit(self):
        from .sample_dialogs import edit_sample
        edit_sample(self, self.cfg, samples.CAT_RELAX, self.current(), self.main.mapper, self.main.side())

    def delete(self):
        from .sample_dialogs import delete_sample
        if delete_sample(self, self.cfg, samples.CAT_RELAX, self.current()):
            self.reload()

    def rename(self):
        from .sample_dialogs import rename_sample
        n = rename_sample(self, self.cfg, samples.CAT_RELAX, self.current())
        if n:
            self.reload(n)

    def upload(self):
        from .sample_dialogs import upload_sample
        upload_sample(self, self.cfg, samples.CAT_RELAX, self.current())

    def preview(self):
        name = self.current()
        if not name:
            return
        self.check = self.main.run_compare(samples.CAT_RELAX, name, self)
        if self.check is None:
            self.panel.set_items([])
            self.banner.setText("")
            return
        if self.check.ok:
            self.banner.setText(t("relax_same"))
            self.banner.setStyleSheet("color:#1e9e4a; font-weight:bold;")
        else:
            self.banner.setText(t("result_diff", n=len(self.check.items)))
            self.banner.setStyleSheet("color:#e8830c; font-weight:bold;")
        self.panel.set_items(self.check.items)

    def apply(self):
        sel = self.panel.selected()
        if not self.check or not sel:
            message(self, "warn", t("warn_title"), t("nothing_selected"))
            return
        if not ask(self, t("relax_dialog_title"), t("relax_confirm", n=len(sel)), kind="warn"):
            return
        self.main.do_fix(self.check, sel, samples.CAT_RELAX, self.current(), self, "RELAX_APPLY")
        self.preview()
