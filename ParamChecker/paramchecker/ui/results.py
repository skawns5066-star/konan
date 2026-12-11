"""결과 목록: 한 줄에 차이 하나, 줄마다 체크박스, 전체 선택/해제, 글자 크게/작게(Ctrl+휠)."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from .. import compare as C
from ..i18n import t
from .common import button

KIND_COLOR = {C.VALUE: "#9a4a00", C.NODECHECK: "#9a4a00", C.MISSING: "#7c2d12", C.EXTRA: "#7c2d12",
              C.FILE_MISSING: "#b91c1c", C.FILE_ERROR: "#b91c1c"}


class ZoomList(QListWidget):
    zoom = Signal(int)

    def wheelEvent(self, ev):
        if ev.modifiers() & Qt.ControlModifier:
            self.zoom.emit(1 if ev.angleDelta().y() > 0 else -1)
            ev.accept()
            return
        super().wheelEvent(ev)


class ResultPanel(QWidget):
    fix_requested = Signal()
    font_changed = Signal(int)

    def __init__(self, fix_text_key="fix_btn", font_pt=15, parent=None, value_key="correct_value"):
        super().__init__(parent)
        self.items = []
        self.value_key = value_key     # 과검 화면은 "정확한 값" 대신 "적용할 값"
        self.font_pt = font_pt
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        self.b_all = button(t("select_all"), slot=lambda: self.set_all(True))
        self.b_none = button(t("select_none"), slot=lambda: self.set_all(False))
        self.count = QLabel("")
        self.count.setObjectName("muted")
        bar.addWidget(self.b_all)
        bar.addWidget(self.b_none)
        bar.addWidget(self.count)
        bar.addStretch(1)
        bar.addWidget(button("A−", slot=lambda: self.change_font(-1)))
        bar.addWidget(button("A+", slot=lambda: self.change_font(1)))
        lay.addLayout(bar)
        self.list = ZoomList()
        self.list.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.list.setWordWrap(True)
        self.list.zoom.connect(self.change_font)
        self.list.itemChanged.connect(lambda _i: self.update_count())
        lay.addWidget(self.list, 1)
        self.fix_btn = button(t(fix_text_key), "warn", self.fix_requested.emit)
        self.fix_btn.setMinimumHeight(54)
        lay.addWidget(self.fix_btn)
        self.list.setStyleSheet("QListWidget::indicator { width: 26px; height: 26px; }")
        self.apply_font()
        self.set_items([])

    def apply_font(self):
        f = self.list.font()
        f.setPointSize(self.font_pt)
        self.list.setFont(f)

    def change_font(self, d):
        self.font_pt = max(10, min(40, self.font_pt + d))
        self.apply_font()
        self.font_changed.emit(self.font_pt)

    def set_items(self, items, tr=None):
        if tr is None:
            vk = self.value_key
            tr = lambda k, **kw: t(vk if k == "correct_value" else k, **kw)  # noqa: E731
        self.items = list(items)
        self.list.blockSignals(True)
        self.list.clear()
        for it in self.items:
            li = QListWidgetItem(C.describe(it, tr))
            if it.fixable:
                li.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable | Qt.ItemIsSelectable)
                li.setCheckState(Qt.Checked)
            else:
                li.setFlags(Qt.ItemIsEnabled)
            li.setForeground(QBrush(QColor(KIND_COLOR.get(it.kind, "#111827"))))
            self.list.addItem(li)
        self.list.blockSignals(False)
        has = any(i.fixable for i in self.items)
        for b in (self.b_all, self.b_none, self.fix_btn):
            b.setEnabled(has)
        self.update_count()

    def set_all(self, on):
        self.list.blockSignals(True)
        for i in range(self.list.count()):
            li = self.list.item(i)
            if li.flags() & Qt.ItemIsUserCheckable:
                li.setCheckState(Qt.Checked if on else Qt.Unchecked)
        self.list.blockSignals(False)
        self.update_count()

    def selected(self):
        out = []
        for i, it in enumerate(self.items):
            li = self.list.item(i)
            if li.flags() & Qt.ItemIsUserCheckable and li.checkState() == Qt.Checked:
                out.append(it)
        return out

    def update_count(self):
        n = len([i for i in self.items if i.fixable])
        self.count.setText(t("selected_count", n=len(self.selected()), total=n) if n else "")
