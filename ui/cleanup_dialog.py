"""Confirmation and results for manual cache cleanup."""
from PySide6.QtWidgets import QDialog, QHBoxLayout, QPushButton, QScrollArea, QVBoxLayout

from .controls import SelectableLabel


class CleanupDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle('清理本机缓存')
        self.setObjectName('canvas')
        self.setFixedWidth(420)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)
        self.summary = SelectableLabel()
        self.summary.setObjectName('sectionTitle')
        self.summary.setWordWrap(True)
        self.detail = SelectableLabel()
        self.detail.setWordWrap(True)
        layout.addWidget(self.summary)
        self.detail_area = QScrollArea()
        self.detail_area.setWidgetResizable(True)
        self.detail_area.setWidget(self.detail)
        self.detail.setAutoFillBackground(False)
        layout.addWidget(self.detail_area)
        actions = QHBoxLayout()
        self.dismiss = QPushButton('取消')
        self.dismiss.setDefault(True)
        self.dismiss.clicked.connect(self.reject)
        self.confirm = QPushButton('确认清理')
        self.confirm.setAutoDefault(False)
        actions.addStretch()
        actions.addWidget(self.dismiss)
        actions.addWidget(self.confirm)
        layout.addLayout(actions)

    def message(self, summary, detail='', *, confirm=False, cancel=False, busy=False):
        self.summary.setText(summary)
        self.detail.setText(detail)
        self.detail_area.setVisible(bool(detail))
        if detail:
            width = self.rect().marginsRemoved(self.layout().contentsMargins()).width()
            self.detail_area.setFixedHeight(min(200, self.detail.heightForWidth(width)))
            self.detail_area.verticalScrollBar().setValue(0)
            self.detail_area.horizontalScrollBar().setValue(0)
        self.confirm.setVisible(confirm)
        self.confirm.setEnabled(confirm)
        self.dismiss.setText('取消' if cancel or confirm else '关闭')
        self.dismiss.setEnabled(not busy)
        self.dismiss.setFocus()
        self.layout().activate()
        self.resize(self.width(), self.layout().totalHeightForWidth(self.width()))

    def reject(self):
        # Once deletion has begun, wait for its result even on Escape or window close.
        if self.dismiss.isEnabled():
            super().reject()
