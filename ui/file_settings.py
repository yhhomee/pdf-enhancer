"""An isolated draft editor for one queue item's existing parameters."""
from PySide6.QtCore import Signal
from PySide6.QtGui import QShortcut, QKeySequence
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QFormLayout,
    QLineEdit, QCheckBox, QPushButton, QGroupBox, QScrollArea)
from pdf_enhancer.selection import page_ranges
from .controls import ReadableComboBox, SelectableLabel


def file_values(item):
    return {'pages':item.settings.get('pages',''),
            'output_scope':item.settings.get('output_scope','selected'),
            'ocr_language':item.settings.get('ocr_language','zh-en'),
            'correct_orientation':item.settings.get('correct_orientation',True)}


class FileSettingsPage(QWidget):
    saved = Signal(object, dict)
    dismissed = Signal()

    def __init__(self,parent=None):
        super().__init__(parent)
        self.item=None;self._page_count=None
        layout=QVBoxLayout(self);layout.setContentsMargins(30,26,30,26);layout.setSpacing(16)
        header=QHBoxLayout();self.back_button=QPushButton('← 返回')
        self.back_button.clicked.connect(self.dismissed)
        title=SelectableLabel('文件设置');title.setObjectName('title')
        header.addWidget(self.back_button);header.addWidget(title);header.addStretch();layout.addLayout(header)
        self.filename=SelectableLabel();self.filename.setWordWrap(True);layout.addWidget(self.filename)
        note=SelectableLabel('仅影响这份文件 · 保存后生效');note.setObjectName('muted');layout.addWidget(note)
        body=QWidget();body_layout=QVBoxLayout(body);body_layout.setContentsMargins(0,0,0,0)
        self.fields=QGroupBox('文件参数');self.fields.setMaximumWidth(760)
        form=QFormLayout(self.fields);form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.pages=QLineEdit();self.pages.setPlaceholderText('全部 / 1-3, 5')
        self.scope=ReadableComboBox();self.scope.addItem('仅导出选中页','selected');self.scope.addItem('保留完整文档','complete')
        self.language=ReadableComboBox();self.language.addItem('中英混合（本地模型）','zh-en')
        self.language.setToolTip('当前仅提供已有本地模型，不会自动下载其他模型。')
        self.orientation=QCheckBox('纠正文本方向')
        self.error=SelectableLabel();self.error.setObjectName('fieldError');self.error.setWordWrap(True);self.error.hide()
        self.scope_note=SelectableLabel('完整文档仅适用于双层 PDF；其他格式仅包含选中页。')
        self.scope_note.setObjectName('muted');self.scope_note.setWordWrap(True)
        orientation_note=SelectableLabel('仅纠正识别时的行级方向，不旋转页面或执行整页纠偏。')
        orientation_note.setObjectName('muted');orientation_note.setWordWrap(True)
        form.addRow(SelectableLabel('处理页码'), self.pages);form.addRow(None, self.error)
        page_note=SelectableLabel('留空或“全部”表示所有页；支持 1-3, 5。');page_note.setObjectName('muted');page_note.setWordWrap(True)
        form.addRow(None, page_note);form.addRow(SelectableLabel('输出范围'), self.scope);form.addRow(None, self.scope_note)
        form.addRow(SelectableLabel('OCR 语言'), self.language);form.addRow(None, self.orientation);form.addRow(None, orientation_note)
        body_layout.addWidget(self.fields);body_layout.addStretch()
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setWidget(body);layout.addWidget(scroll,1)
        buttons=QHBoxLayout();buttons.addStretch()
        self.cancel_button=QPushButton('取消');self.cancel_button.clicked.connect(self.dismissed)
        self.save_button=QPushButton('保存并返回');self.save_button.setObjectName('primary');self.save_button.clicked.connect(self._save)
        buttons.addWidget(self.cancel_button);buttons.addWidget(self.save_button);layout.addLayout(buttons)
        self.scope.currentIndexChanged.connect(self._scope_changed)
        self._escape=QShortcut(QKeySequence('Escape'),self);self._escape.activated.connect(self.dismissed)

    def load(self,item):
        self.item=item;values=file_values(item)
        self._page_count=(item.inspection or {}).get('inspection',{}).get('page_count')
        self.filename.setText(item.source.name+(f' · {self._page_count} 页' if self._page_count else ''))
        self.filename.setToolTip(str(item.source))
        self.pages.setText(values['pages']);self.scope.setCurrentIndex(self.scope.findData(values['output_scope']))
        self.language.setCurrentIndex(self.language.findData(values['ocr_language']))
        self.orientation.setChecked(values['correct_orientation']);self.error.hide();self._scope_changed()
        editable=item.status=='pending'
        for control in (self.pages, self.scope, self.language, self.orientation):
            control.setEnabled(editable)
        self.save_button.setVisible(editable);self.cancel_button.setVisible(editable)

    def _scope_changed(self,*_):
        self.scope_note.setVisible(self.scope.currentData()=='complete')

    def _save(self):
        if self.item is None or self.item.status!='pending':return
        count=(self.item.inspection or {}).get('inspection',{}).get('page_count',self._page_count)
        try:page_ranges(self.pages.text(),count)
        except ValueError:
            self.error.setText('请输入有效页码，如 1-3, 5，不能倒序。'+(f'页码应在 1–{count} 范围内。' if count else ''))
            self.error.show();self.pages.setFocus();return
        self.error.hide()
        self.saved.emit(self.item,{'pages':self.pages.text(),'output_scope':self.scope.currentData(),
                                  'ocr_language':self.language.currentData(),'correct_orientation':self.orientation.isChecked()})
