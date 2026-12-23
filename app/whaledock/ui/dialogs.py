"""Small dark modal dialogs (no native white QMessageBox flashes)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .theme import BORDER, MUTED, RED, TEXT, TEXT_SOFT


class ConfirmDialog(QDialog):
    def __init__(
        self,
        parent: QWidget | None,
        title: str,
        message: str,
        *,
        confirm_text: str = "确定",
        cancel_text: str = "取消",
        danger: bool = False,
    ):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(True)
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.setMinimumWidth(420)
        self.setMaximumWidth(480)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 18, 18, 18)
        frame = QFrame()
        frame.setObjectName("confirmCard")
        frame.setStyleSheet(
            f"QFrame#confirmCard {{ background: #131e25; border: 1px solid #2c3e48; border-radius: 16px; }}"
        )
        shadow = QGraphicsDropShadowEffect(frame)
        shadow.setBlurRadius(34)
        shadow.setOffset(0, 10)
        shadow.setColor(QColor(0, 0, 0, 170))
        frame.setGraphicsEffect(shadow)
        outer.addWidget(frame)

        layout = QVBoxLayout(frame)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(10)
        title_label = QLabel(title)
        title_label.setTextFormat(Qt.TextFormat.PlainText)
        title_label.setStyleSheet(f"color: {TEXT}; font-size: 18px; font-weight: 700;")
        layout.addWidget(title_label)
        msg = QLabel(message)
        msg.setTextFormat(Qt.TextFormat.PlainText)
        msg.setWordWrap(True)
        msg.setStyleSheet(f"color: {MUTED}; font-size: 12.5px; line-height: 1.5;")
        layout.addWidget(msg)
        layout.addSpacing(8)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        row.addStretch(1)
        cancel = QPushButton(cancel_text)
        cancel.setProperty("variant", "secondary")
        cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        confirm = QPushButton(confirm_text)
        confirm.setProperty("variant", "danger" if danger else "primary")
        confirm.setCursor(Qt.CursorShape.PointingHandCursor)
        confirm.clicked.connect(self.accept)
        row.addWidget(confirm)
        layout.addLayout(row)
        self._confirm = confirm

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        parent = self.parentWidget()
        if parent is not None:
            geo = parent.window().frameGeometry()
            self.adjustSize()
            self.move(geo.center().x() - self.width() // 2, geo.center().y() - self.height() // 2)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.reject()
            return
        super().keyPressEvent(event)


def confirm(
    parent: QWidget | None,
    title: str,
    message: str,
    *,
    confirm_text: str = "确定",
    cancel_text: str = "取消",
    danger: bool = False,
) -> bool:
    dialog = ConfirmDialog(
        parent,
        title,
        message,
        confirm_text=confirm_text,
        cancel_text=cancel_text,
        danger=danger,
    )
    return dialog.exec() == QDialog.DialogCode.Accepted

