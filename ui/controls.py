"""Consistent styled popup rendering across native desktop themes."""
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QApplication, QComboBox, QListView, QMenu, QStyledItemDelegate, QLabel, QSizePolicy


class SelectableLabel(QLabel):
    def __init__(self, text='', parent=None):
        super().__init__(text, parent)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse |
                                     Qt.TextInteractionFlag.TextSelectableByKeyboard)


class ElidedLabel(SelectableLabel):
    """One-line text that yields space to the file's status and actions."""
    def __init__(self,text='',parent=None):
        super().__init__(parent=parent)
        self._full_text=text
        self.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        self.setText(text)

    def setText(self,text):
        self._full_text=text
        display = self.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, self.contentsRect().width())
        if display != self.text():
            super().setText(display)

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.StandardKey.Copy) and self.text() != self._full_text:
            QApplication.clipboard().setText(self._full_text)
            event.accept()
        else:
            super().keyPressEvent(event)

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        copy_full = menu.addAction('复制完整文本')
        if menu.exec(event.globalPos()) == copy_full:
            QApplication.clipboard().setText(self._full_text)

    def minimumSizeHint(self):
        return QSize(0,super().minimumSizeHint().height())

    def resizeEvent(self,event):
        self.setText(self._full_text)
        super().resizeEvent(event)


class ReadableComboBox(QComboBox):
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setView(QListView(self))
        self.setItemDelegate(QStyledItemDelegate(self.view()))
        self.view().setMouseTracking(True)
