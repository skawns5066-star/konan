"""견본 추가 / 수정 화면과 견본 관리(추가·수정·삭제·이름변경·공유 올리기) 동작."""
import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QDialog, QFileDialog, QGridLayout, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QRadioButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout)

from .. import config, logger, samples, spec_edit
from ..compare import LIGHTS
from ..i18n import t
from ..xmlspec import pretty_number, to_number
from .common import ask, ask_text, button, message, require_password, RED, ORANGE


# ---------------------------------------------------------------- 추가
class AddSampleDialog(QDialog):
    def __init__(self, parent, default_side=None):
        super().__init__(parent)
        self.setWindowTitle(t("add_title"))
        self.resize(820, 460)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(t("add_how")))
        self.mode = QButtonGroup(self)
        self.r_side = QRadioButton(t("add_side_folder"))
        self.r_lights = QRadioButton(t("add_light_folders"))
        self.r_zip = QRadioButton(t("add_zip"))
        for i, r in enumerate((self.r_side, self.r_lights, self.r_zip)):
            self.mode.addButton(r, i)
            lay.addWidget(r)
        self.r_side.setChecked(True)

        g = QGridLayout()
        g.addWidget(QLabel(t("sample_name")), 0, 0)
        self.name = QLineEdit()
        g.addWidget(self.name, 0, 1, 1, 2)
        g.addWidget(QLabel(t("side_label")), 1, 0)
        self.side = QComboBox()
        self.side.addItems(["TOP", "BOTTOM"])
        if default_side in ("TOP", "BOTTOM"):
            self.side.setCurrentText(default_side)
        g.addWidget(self.side, 1, 1)
        g.addWidget(QLabel(t("source_label")), 2, 0)
        self.src = QLineEdit()
        g.addWidget(self.src, 2, 1)
        g.addWidget(button(t("browse"), slot=self.browse_main), 2, 2)
        self.light_edits = []
        for i in range(3):
            lb = QLabel(t("light_folder", n=i + 1, i=i))
            e = QLineEdit()
            b = button(t("browse"), slot=lambda _=False, k=i: self.browse_light(k))
            g.addWidget(lb, 3 + i, 0)
            g.addWidget(e, 3 + i, 1)
            g.addWidget(b, 3 + i, 2)
            self.light_edits.append((lb, e, b))
        lay.addLayout(g)
        lay.addStretch(1)
        bar = QHBoxLayout()
        bar.addStretch(1)
        bar.addWidget(button(t("cancel"), slot=self.reject))
        bar.addWidget(button(t("ok"), "primary", self.accept))
        lay.addLayout(bar)
        self.mode.idToggled.connect(lambda *_: self.refresh())
        self.refresh()

    def refresh(self):
        m = self.mode.checkedId()
        self.src.setEnabled(m in (0, 2))
        self.side.setEnabled(m in (0, 1))
        for lb, e, b in self.light_edits:
            for w in (lb, e, b):
                w.setEnabled(m == 1)

    def browse_main(self):
        if self.mode.checkedId() == 2:
            p, _ = QFileDialog.getOpenFileName(self, t("add_zip"), "", "zip (*.zip)")
        else:
            p = QFileDialog.getExistingDirectory(self, t("add_side_folder"))
        if p:
            p = os.path.normpath(p)
            self.src.setText(p)
            side = samples.side_from_name(p)
            if side:
                self.side.setCurrentText(side)
            if not self.name.text().strip():
                base = os.path.splitext(os.path.basename(p))[0]
                parent = os.path.basename(os.path.dirname(p))
                self.name.setText(parent if side and parent else base)

    def browse_light(self, k):
        p = QFileDialog.getExistingDirectory(self, t("light_folder", n=k + 1, i=k))
        if p:
            self.light_edits[k][1].setText(os.path.normpath(p))

    def collect(self):
        """-> (방식, 이름, 가져올 내용). 방식 2(zip) 는 내용 대신 zip 경로."""
        m = self.mode.checkedId()
        name = self.name.text().strip()
        if m == 2:
            return m, name, self.src.text().strip()
        side = self.side.currentText()
        if m == 0:
            folder = self.src.text().strip()
            if not os.path.isdir(folder):
                return m, name, {}
            # TOP/BOTTOM 폴더 자체 -> 그 안의 LIGHT 폴더들, 모델 폴더 -> 안의 TOP/BOTTOM 모두,
            # 이름이 TOP/BOTTOM 이 아닌 폴더 -> 고른 TOP/BOTTOM 으로
            lights = samples.collect_side_folder(folder)
            if lights:
                return m, name, {samples.side_from_name(folder) or side: lights}
            return m, name, samples.find_sides(folder)
        lights = {}
        for i, (_lb, e, _b) in enumerate(self.light_edits):
            p = e.text().strip()
            if not p:
                continue
            f = os.path.join(p, "InspectionSpec.xml") if os.path.isdir(p) else p
            if os.path.isfile(f):
                lights[LIGHTS[i]] = f
        return m, name, ({side: lights} if lights else {})


def add_sample(parent, cfg, cat, default_side):
    if not require_password(parent, cfg):
        return None
    d = AddSampleDialog(parent, default_side)
    while d.exec():
        m, name, content = d.collect()
        if not samples.valid_name(name):
            message(parent, "warn", t("add_title"), t("invalid_name"))
            continue
        replace = False
        if name in samples.list_samples(cat):
            if not ask(parent, t("add_title"), t("add_exists")):
                continue
            samples.backup_sample(cat, name, config.backup_root(cfg), "before_add")
            replace = True
        try:
            if m == 2:
                sides = samples.import_zip(cat, name, content, replace=replace)
                src = content
            else:
                if not content or not any(content.values()):
                    message(parent, "warn", t("add_title"), t("add_nothing"))
                    continue
                src = d.src.text() if m == 0 else "; ".join(e.text() for _l, e, _b in d.light_edits)
                samples.import_files(cat, name, content, source=src, replace=replace)
                sides = sorted(content)
        except samples.SampleError as e:
            message(parent, "error", t("add_title"), str(e))
            logger.log("SAMPLE_ADD", "실패 [%s] %s: %s" % (cat, name, e))
            continue
        lights = {s: samples.lights_of(cat, name, s) for s in sides}
        logger.log("SAMPLE_ADD", "[%s] %s (%s) 출처: %s" % (cat, name, ", ".join(sides), src),
                   ["%s: %s" % (s, ", ".join(v)) for s, v in lights.items()])
        message(parent, "ok", t("add_title"), t("add_done", name=name, sides=", ".join(sides)))
        return name
    return None


def delete_sample(parent, cfg, cat, name):
    if not name or not require_password(parent, cfg):
        return False
    if not ask(parent, t("btn_delete"), t("delete_confirm", name=name), kind="warn"):
        return False
    try:
        dst = samples.delete_sample(cat, name, config.backup_root(cfg))
    except (samples.SampleError, OSError) as e:
        message(parent, "error", t("btn_delete"), str(e))
        return False
    logger.log("SAMPLE_DELETE", "[%s] %s -> 보관: %s" % (cat, name, dst))
    return True


def rename_sample(parent, cfg, cat, name):
    if not name or not require_password(parent, cfg):
        return None
    new = ask_text(parent, t("btn_rename"), t("rename_prompt"), name)
    if not new or new.strip() == name:
        return None
    new = new.strip()
    try:
        samples.rename_sample(cat, name, new)
    except (samples.SampleError, OSError) as e:
        message(parent, "error", t("btn_rename"), str(e))
        return None
    logger.log("SAMPLE_RENAME", "[%s] %s -> %s" % (cat, name, new))
    return new


# ---------------------------------------------------------------- 수정 화면
class EditorDialog(QDialog):
    COLS = ("light", "name", "value", "min", "max")

    def __init__(self, parent, cfg, cat, name, mapper, side):
        super().__init__(parent)
        self.cfg, self.cat, self.name, self.mapper = cfg, cat, name, mapper
        self.setWindowTitle(t("editor_title", name=name))
        self.resize(1300, 820)
        self.rows = []
        self.changes = {}     # 행 번호 -> 새 값
        self.saved = False    # 한 번이라도 저장했는지 (닫은 뒤 공유 폴더 자동 동기화용)
        lay = QVBoxLayout(self)
        f = QHBoxLayout()
        self.side = QComboBox()
        sides = samples.sides_of(cat, name) or ["TOP", "BOTTOM"]
        self.side.addItems(sides)
        if side in sides:
            self.side.setCurrentText(side)
        self.light = QComboBox()
        self.light.addItem(t("all"), "")
        for i, l in enumerate(LIGHTS):
            self.light.addItem(t("light_n", n=i + 1), l)
        self.node = QComboBox()
        self.node.setEditable(True)
        self.node.setMinimumWidth(260)
        self.search = QLineEdit()
        self.search.setPlaceholderText(t("filter_name"))
        f.addWidget(QLabel("TOP/BOTTOM"))
        f.addWidget(self.side)
        f.addWidget(QLabel(t("filter_light")))
        f.addWidget(self.light)
        f.addWidget(QLabel(t("filter_node")))
        f.addWidget(self.node, 1)
        f.addWidget(self.search, 2)
        lay.addLayout(f)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels([t("filter_light"), t("col_name"), t("col_value"),
                                              t("col_min"), t("col_max")])
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(1, QHeaderView.Stretch)
        for c in (0, 2, 3, 4):
            hh.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        lay.addWidget(self.table, 1)
        self.status = QLabel("")
        bar = QHBoxLayout()
        bar.addWidget(self.status, 1)
        bar.addWidget(button(t("close"), slot=self.close))
        self.save_btn = button(t("save"), "primary", self.save)
        bar.addWidget(self.save_btn)
        lay.addLayout(bar)
        self.side.currentIndexChanged.connect(self.load)
        self.light.currentIndexChanged.connect(self.apply_filter)
        self.node.editTextChanged.connect(self.apply_filter)
        self.search.textChanged.connect(self.apply_filter)
        self.table.itemChanged.connect(self.on_changed)
        self.load()

    def side_dir(self):
        return os.path.join(samples.sample_dir(self.cat, self.name), self.side.currentText())

    def load(self):
        if self.changes and not ask(self, t("editor_title", name=self.name), t("editor_unsaved")):
            return
        self.changes = {}
        try:
            self.rows = spec_edit.rows_for_side(self.side_dir(), self.mapper)
        except Exception as e:     # noqa: BLE001
            message(self, "error", t("error_title"), str(e))
            self.rows = []
        # 표를 채우는 동안 화면 갱신/열 너비 자동 계산을 멈춘다. 켜 둔 채로 수천 줄을 넣으면 한 줄마다
        # 전체 열 너비를 다시 계산해서(줄 수의 제곱만큼) 저장 후 다시 읽을 때 프로그램이 멈춘 것처럼 됐다.
        hh = self.table.horizontalHeader()
        self.table.setUpdatesEnabled(False)
        for c in (0, 2, 3, 4):
            hh.setSectionResizeMode(c, QHeaderView.Interactive)
        self.table.blockSignals(True)
        self.table.clearContents()
        self.table.setRowCount(len(self.rows))
        nodes = []
        for r, row in enumerate(self.rows):
            vals = [t("light_n", n=row.light_no),
                    row.name + (" (NodeCheck)" if row.attr == "NodeCheck"
                                else (" (%s)" % row.attr[-1] if row.attr in ("ValR", "ValG", "ValB") else "")),
                    pretty_number(row.value), pretty_number(row.min) if row.min is not None else "",
                    pretty_number(row.max) if row.max is not None else ""]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if c != 2:
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(r, c, it)
            if row.node_name and row.node_name not in nodes:
                nodes.append(row.node_name)
        self.table.blockSignals(False)
        for c in (0, 2, 3, 4):
            self.table.resizeColumnToContents(c)
        self.table.setUpdatesEnabled(True)
        cur = self.node.currentText()
        self.node.blockSignals(True)
        self.node.clear()
        self.node.addItem("")
        self.node.addItems(nodes)
        self.node.setEditText(cur)
        self.node.blockSignals(False)
        self.apply_filter()
        self.update_status()

    def apply_filter(self):
        light = self.light.currentData()
        node = self.node.currentText().strip().lower()
        q = self.search.text().strip().lower()
        for r, row in enumerate(self.rows):
            show = (not light or row.light == light) and (not node or node in (row.node_name or "").lower()) \
                and (not q or q in row.name.lower() or q in str(row.param_key or ""))
            self.table.setRowHidden(r, not show)

    def on_changed(self, item):
        if item.column() != 2:
            return
        r = item.row()
        row = self.rows[r]
        text = item.text().strip()
        self.table.blockSignals(True)
        if to_number(text) is None:
            message(self, "warn", t("error_title"), t("not_number", v=text))
            item.setText(pretty_number(self.changes.get(r, row.value)))
        elif to_number(text) == to_number(row.value):
            self.changes.pop(r, None)
            item.setBackground(QBrush())
            item.setToolTip("")
        else:
            self.changes[r] = text
            if row.out_of_range(text):
                item.setBackground(QBrush(QColor("#fecaca")))
                item.setToolTip(t("range_warn", min=pretty_number(row.min), max=pretty_number(row.max)))
                message(self, "warn", t("warn_title"), row.label(t("light_n", n=row.light_no)) + "\n" +
                        t("range_warn", min=pretty_number(row.min), max=pretty_number(row.max)))
            else:
                item.setBackground(QBrush(QColor("#fde68a")))
                item.setToolTip("")
        self.table.blockSignals(False)
        self.update_status()

    def update_status(self):
        n = len(self.changes)
        self.status.setText(t("changed_count", n=n) if n else "")
        self.status.setStyleSheet("color:%s; font-weight:bold;" % ORANGE if n else "")
        self.save_btn.setEnabled(bool(n))

    def save(self):
        if not self.changes:
            return
        bad = [self.rows[r] for r, v in self.changes.items() if self.rows[r].out_of_range(v)]
        if bad:
            lst = "\n".join(b.label(t("light_n", n=b.light_no)) for b in bad[:20])
            if not ask(self, t("warn_title"), t("out_of_range", n=len(bad), list=lst), kind="warn"):
                return
        try:
            bdir = samples.backup_sample(self.cat, self.name, config.backup_root(self.cfg), "edit")
            changes = [(self.rows[r], v) for r, v in sorted(self.changes.items())]
            spec_edit.save_changes(changes)
            samples.write_meta(self.cat, self.name, modified=__import__("datetime").datetime.now()
                               .strftime("%Y-%m-%d %H:%M:%S"))
        except Exception as e:      # noqa: BLE001
            logger.log("SAMPLE_EDIT", "실패 [%s] %s: %s" % (self.cat, self.name, e))
            message(self, "error", t("fix_fail_title"), str(e))
            return
        lines = ["%s : %s -> %s" % (row.label("LIGHT%d" % (row.light_no - 1)), pretty_number(row.value),
                                    pretty_number(v)) for row, v in changes]
        logger.log("SAMPLE_EDIT", "[%s] %s %s 값 %d개 변경, 변경 전 백업: %s" % (
            self.cat, self.name, self.side.currentText(), len(changes), bdir), lines)
        # 저장 후에는 표 전체를 다시 만들지 않고, 바꾼 줄만 '현재 값'으로 고정하고 색을 지운다.
        self.table.blockSignals(True)
        for r, v in self.changes.items():
            self.rows[r].value = v
            it = self.table.item(r, 2)
            it.setText(pretty_number(v))
            it.setBackground(QBrush())
            it.setToolTip("")
        self.table.blockSignals(False)
        self.changes = {}
        self.saved = True
        self.update_status()
        message(self, "ok", t("save"), t("editor_saved", n=len(changes), path=bdir))

    def closeEvent(self, ev):
        if self.changes and not ask(self, t("editor_title", name=self.name), t("editor_unsaved")):
            ev.ignore()
            return
        ev.accept()


def edit_sample(parent, cfg, cat, name, mapper, side):
    """-> 저장한 것이 있으면 True"""
    if not name or not require_password(parent, cfg):
        return False
    d = EditorDialog(parent, cfg, cat, name, mapper, side)
    d.exec()
    return d.saved
