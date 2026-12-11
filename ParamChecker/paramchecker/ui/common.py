"""공통 UI: 스타일(둥근 카드/버튼, 큰 글씨), 언어에 맞는 메시지 창, 비밀번호 입력."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit,
                               QPushButton, QVBoxLayout, QWidget)

from ..i18n import t

GREEN, ORANGE, RED, BLUE, GRAY = "#1e9e4a", "#e8830c", "#d62828", "#2563eb", "#6b7280"
FONT_FAMILIES = ["Malgun Gothic", "Microsoft JhengHei UI", "Segoe UI", "Noto Sans CJK KR", "Noto Sans"]


def stylesheet(pt):
    big = pt + 2
    return """
    QWidget { font-size: %(pt)dpt; color: #1f2937; }
    QMainWindow, QDialog { background: #eef1f5; }
    QFrame#card { background: white; border-radius: 14px; border: 1px solid #dde2ea; }
    QLabel#cardTitle { font-size: %(big)dpt; font-weight: bold; color: #111827; }
    QLabel#muted { color: #6b7280; }
    QPushButton { background: #f3f4f6; border: 1px solid #cfd5df; border-radius: 10px; padding: 8px 16px; }
    QPushButton:hover { background: #e5e9f0; }
    QPushButton:pressed { background: #d6dbe4; }
    QPushButton:disabled { color: #9ca3af; background: #f5f5f5; }
    QPushButton#primary { background: %(blue)s; color: white; border: none; font-weight: bold; }
    QPushButton#primary:hover { background: #1d4ed8; }
    QPushButton#primary:disabled { background: #93c5fd; }
    QPushButton#warn { background: %(orange)s; color: white; border: none; font-weight: bold; }
    QPushButton#warn:hover { background: #c96f06; }
    QPushButton#warn:disabled { background: #f6d2a8; color: #fff7ed; }
    QPushButton#danger { background: %(red)s; color: white; border: none; font-weight: bold; }
    QPushButton#big { background: %(blue)s; color: white; border: none; font-weight: bold;
                      font-size: %(huge)dpt; border-radius: 14px; padding: 14px 24px; }
    QPushButton#big:hover { background: #1d4ed8; }
    QLineEdit, QComboBox, QPlainTextEdit, QListWidget, QTableWidget, QSpinBox {
        background: white; border: 1px solid #cfd5df; border-radius: 8px; padding: 5px; }
    QListWidget::item { padding: 6px 4px; border-bottom: 1px solid #f0f2f5; }
    QListWidget::item:selected { background: #dbeafe; color: #111827; }
    QHeaderView::section { background: #f3f4f6; padding: 6px; border: none; font-weight: bold; }
    QRadioButton, QCheckBox { spacing: 8px; }
    QScrollBar:vertical { width: 22px; }
    QFrame#header { background: white; border-bottom: 1px solid #dde2ea; }
    QPushButton#tab { background: #eef1f5; border: 1px solid #cfd5df; border-radius: 12px;
                      padding: 10px 34px; font-size: %(big)dpt; font-weight: bold; color: #4b5563; }
    QPushButton#tab:hover { background: #e2e8f0; }
    QPushButton#tab:checked { background: %(blue)s; color: white; border: none; }
    QFrame#commonBar { background: #f8fafc; border-bottom: 1px solid #e5e7eb; }
    QTabWidget::pane { border: none; }
    QTabBar::tab { padding: 8px 26px; font-weight: bold; background: #eef1f5; border-top-left-radius: 10px;
                   border-top-right-radius: 10px; margin-right: 4px; }
    QTabBar::tab:selected { background: %(blue)s; color: white; }
    """ % {"pt": pt, "big": big, "huge": pt + 8, "blue": BLUE, "orange": ORANGE, "red": RED}


def app_font(pt):
    f = QFont()
    f.setFamilies(FONT_FAMILIES)
    f.setPointSize(pt)
    return f


class Card(QFrame):
    def __init__(self, title=None, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(16, 12, 16, 14)
        self.lay.setSpacing(8)
        if title:
            lb = QLabel(title)
            lb.setObjectName("cardTitle")
            self.lay.addWidget(lb)


def button(text, kind=None, slot=None):
    b = QPushButton(text)
    if kind:
        b.setObjectName(kind)
    if slot:
        b.clicked.connect(slot)
    b.setCursor(Qt.PointingHandCursor)
    return b


class MessageDialog(QDialog):
    """kind: info | ok | warn | error | question. error 는 빨간 머리띠로 눈에 띄게."""

    COLORS = {"info": BLUE, "ok": GREEN, "warn": ORANGE, "error": RED, "question": BLUE}

    def __init__(self, parent, kind, title, text, details="", buttons=None, entry=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.result_value = None
        color = self.COLORS.get(kind, BLUE)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 14)
        head = QLabel(("⚠  " if kind in ("warn", "error") else "") + title)
        head.setStyleSheet("background:%s; color:white; font-weight:bold; padding:12px 18px;" % color)
        lay.addWidget(head)
        body = QVBoxLayout()
        body.setContentsMargins(18, 8, 18, 0)
        lay.addLayout(body)
        lb = QLabel(text)
        lb.setWordWrap(True)
        lb.setTextInteractionFlags(Qt.TextSelectableByMouse)
        if kind == "error":
            lb.setStyleSheet("color:%s; font-weight:bold;" % RED)
        body.addWidget(lb)
        if details:
            d = QPlainTextEdit(details)
            d.setReadOnly(True)
            d.setMinimumHeight(140)
            body.addWidget(d)
        self.entry = None
        if entry:
            self.entry = QLineEdit()
            if entry == "secret":
                self.entry.setEchoMode(QLineEdit.Password)
            body.addWidget(self.entry)
        bar = QHBoxLayout()
        bar.addStretch(1)
        buttons = buttons or [("ok", True)]
        for i, (key, val) in enumerate(buttons):
            last = i == len(buttons) - 1
            b = button(t(key), ("danger" if kind == "error" else "primary") if last else None,
                       lambda _=False, v=val: self._done(v))
            b.setDefault(last)
            bar.addWidget(b)
        body.addLayout(bar)
        self.setMinimumWidth(520)
        if details:
            self.resize(760, 420)

    def _done(self, v):
        self.result_value = v
        self.accept()


def message(parent, kind, title, text, details=""):
    MessageDialog(parent, kind, title, text, details).exec()


def ask(parent, title, text, details="", kind="question"):
    d = MessageDialog(parent, kind, title, text, details, buttons=[("no", False), ("yes", True)])
    d.exec()
    return bool(d.result_value)


def ask_text(parent, title, text, initial="", secret=False):
    d = MessageDialog(parent, "question", title, text, buttons=[("cancel", None), ("ok", True)],
                      entry="secret" if secret else "text")
    d.entry.setText(initial)
    d.entry.selectAll()
    d.entry.setFocus()
    d.exec()
    return d.entry.text() if d.result_value else None


def require_password(parent, cfg):
    from .. import shared
    pw = ask_text(parent, t("pw_title"), t("pw_prompt"), secret=True)
    if pw is None:
        return False
    if not shared.verify_password(cfg, pw):
        message(parent, "error", t("pw_title"), t("pw_wrong"))
        return False
    return True


def hline():
    f = QFrame()
    f.setFrameShape(QFrame.HLine)
    f.setStyleSheet("color:#e5e7eb;")
    return f


def row(*widgets, stretch_last=False):
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    for x in widgets:
        if x == "stretch":
            h.addStretch(1)
        else:
            h.addWidget(x)
    if stretch_last:
        h.addStretch(1)
    return w
