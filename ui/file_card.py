"""Compact file rows with a separate entry point for per-file editing."""
from PySide6.QtCore import QEvent, Signal, Qt
from PySide6.QtWidgets import QFrame, QVBoxLayout, QHBoxLayout, QPushButton, QSizePolicy
from .controls import ElidedLabel, SelectableLabel
from .error_messages import result_reason


class FileCard(QFrame):
    selected = Signal()
    settings_requested = Signal()
    remove_requested = Signal()
    retry_requested = Signal()

    def __init__(self,item,parent=None):
        super().__init__(parent)
        self.setObjectName('fileCard');self.item=item
        layout=QVBoxLayout(self);layout.setContentsMargins(12,8,12,8);layout.setSpacing(6)
        row=QHBoxLayout();row.setSpacing(8)
        self.title=ElidedLabel(item.source.name);self.title.setToolTip(str(item.source));self.title.setStyleSheet('font-weight:600;')
        self.status=SelectableLabel();self.status.setObjectName('muted')
        self.status.setSizePolicy(QSizePolicy.Policy.Fixed,QSizePolicy.Policy.Preferred)
        self.summary=ElidedLabel();self.summary.setObjectName('muted')
        self.settings_button=QPushButton('设置');self.settings_button.setObjectName('rowButton');self.settings_button.clicked.connect(self.settings_requested)
        self.remove=QPushButton('移除');self.remove.setObjectName('rowButton');self.remove.setToolTip('从列表移除，不删除文件');self.remove.clicked.connect(self.remove_requested)
        self.retry=QPushButton('重新加入');self.retry.setObjectName('rowButton');self.retry.clicked.connect(self.retry_requested)
        row.addWidget(self.title,2);row.addWidget(self.status);row.addWidget(self.summary,3)
        row.addWidget(self.settings_button);row.addWidget(self.remove);row.addWidget(self.retry);layout.addLayout(row)
        self.error=SelectableLabel();self.error.setObjectName('fieldError');self.error.setWordWrap(True);layout.addWidget(self.error)
        for label in (self.title, self.status, self.summary, self.error):
            label.installEventFilter(self)
        self.refresh(False)

    def eventFilter(self, watched, event):
        # Select the row without consuming the label's drag/copy gesture.
        if event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            self.selected.emit()
        return super().eventFilter(watched, event)

    def refresh(self,busy):
        item=self.item;preview=item.inspection
        self.title.setText(item.source.name);self.title.setToolTip(str(item.source))
        self.settings_button.setEnabled(not busy)
        self.remove.setEnabled(not busy and item.status=='pending')
        self.retry.setVisible(item.status in {'failed','cancelled','rejected'});self.retry.setEnabled(not busy)
        pages=item.settings.get('pages','').strip()
        summary=('全部页' if pages in {'','全部'} else '第 '+pages+' 页')+' · '+('保留完整文档' if item.settings.get('output_scope')=='complete' else '仅导出选中页')
        if not item.settings.get('correct_orientation',True):summary+=' · 方向纠正关'
        self.summary.setText(summary);self.summary.setToolTip(summary)
        labels={'pending':'待处理','checking':'检查中','processing':'处理中','paused':'已暂停','ok':'完成','failed':'失败','rejected':'检查未通过','cancelled':'已取消'}
        error='';count=(preview or {}).get('inspection',{}).get('page_count')
        if item.status=='pending' and preview is None:text='检查中…'
        elif item.status=='pending' and (preview.get('status')!='ok' or not preview.get('admission',{}).get('allowed')):
            text='检查未通过';error=result_reason(preview)
        else:text=labels[item.status]
        if item.status in {'failed','rejected','cancelled'}:
            error='已取消，可重新加入。' if item.status=='cancelled' else result_reason(item.result or {})
        self.status.setText((f'{count} 页 · ' if count else '')+text)
        self.error.setText(error);self.error.setVisible(bool(error))
