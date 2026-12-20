"""User-facing processing choices mapped to the existing core Options."""
import json
import os
from pathlib import Path
import sys

from PySide6.QtCore import Signal, Qt
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QFormLayout,
                               QCheckBox, QSpinBox, QHBoxLayout, QPushButton, QButtonGroup, QSizePolicy, QAbstractSpinBox)
from pdf_enhancer.cache import write_json
from pdf_enhancer.pipeline import Options
from .controls import ReadableComboBox, SelectableLabel


def preferences_path():
    if sys.platform == 'darwin':
        root = Path.home()/'Library'/'Application Support'
    elif sys.platform == 'win32':
        root = Path(os.environ.get('LOCALAPPDATA') or Path.home()/'AppData'/'Local')
    else:
        root = Path.home()/'.config'
    return root/'pdf-enhancer'/'preferences.json'


def load_preferences():
    try:
        data = json.loads(preferences_path().read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_preferences(data):
    path = preferences_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, data)


class SegmentedModes(QWidget):
    currentIndexChanged = Signal(int)

    def __init__(self,parent=None):
        super().__init__(parent)
        layout=QHBoxLayout(self);layout.setContentsMargins(0,0,0,0);layout.setSpacing(6)
        self.group=QButtonGroup(self)
        for index,text in enumerate(['仅 OCR','OCR＋超分']):
            button=QPushButton(text);button.setObjectName('segment');button.setCheckable(True)
            self.group.addButton(button,index);layout.addWidget(button)
        self.group.button(0).setChecked(True)
        self.group.idClicked.connect(self.currentIndexChanged)

    def count(self):return 2
    def currentIndex(self):return self.group.checkedId()
    def setCurrentIndex(self,index):
        if index in (0,1) and index!=self.currentIndex():
            self.group.button(index).setChecked(True);self.currentIndexChanged.emit(index)


DEFAULT_AI_OCR_SOURCE = 'original'
OCR_SOURCE_HELP = {
    'enhanced': '对超分后的图识别，适合模糊、字小的页面；AI 可能改变字形，不保证提高准确率。',
    'original': '对原始渲染图识别；超分图只用于显示。',
}


class ProcessingSettings(QWidget):
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        form = QFormLayout();self.form=form
        form.setContentsMargins(0,0,0,0)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter)
        form.setVerticalSpacing(10)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.mode = SegmentedModes()
        self.mode.group.button(0).setToolTip('保留原PDF图像编码与分辨率，只添加可搜索文字层。')
        self.mode.group.button(1).setToolTip('AI 可能改变字形；超分失败时使用基础渲染图。')
        self.export_formats = ('layered','txt')
        self.ocr_source = ReadableComboBox()
        for label, value in [('超分后图像', 'enhanced'), ('原图', 'original')]:
            self.ocr_source.addItem(label, value)
            self.ocr_source.setItemData(self.ocr_source.count()-1, OCR_SOURCE_HELP[value], Qt.ItemDataRole.ToolTipRole)
        self._enhanced_ocr_source = DEFAULT_AI_OCR_SOURCE
        self.preset = ReadableComboBox()
        for label, value in [('保留原始图像（不压缩）','original'), ('无损', 'lossless'), ('平衡（默认）', 'balanced'), ('紧凑', 'compact')]:
            self.preset.addItem(label, value)
        self._enhanced_preset = 'balanced'
        self._was_enhanced = False
        form.addRow(SelectableLabel('处理方式'), self.mode)
        form.addRow(SelectableLabel('识别来源'), self.ocr_source)
        layout.addLayout(form)
        self.advanced_heading=SelectableLabel('高级设置');self.advanced_heading.setObjectName('sectionTitle')
        self.advanced_heading.setContentsMargins(0,8,0,2);form.addRow(self.advanced_heading)
        dpi_row = QWidget(); dpi_layout = QHBoxLayout(dpi_row); dpi_layout.setContentsMargins(0,0,0,0)
        self.dpi_row=dpi_row
        self.custom_dpi = QCheckBox('自定义 DPI')
        self.dpi = QSpinBox(); self.dpi.setRange(72,600); self.dpi.setValue(200)
        self.dpi.setObjectName('dpiInput')
        self.dpi.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        dpi_layout.addWidget(self.custom_dpi); dpi_layout.addWidget(self.dpi); dpi_layout.addStretch()
        self.mixed_policy = ReadableComboBox()
        for label,value in [('先不处理，查看问题','error'), ('保留这些页','preserve'), ('整页重新识别','redo')]:
            self.mixed_policy.addItem(label,value)
        self._mixed_policies = {False: 'preserve', True: 'redo'}
        self.mixed_policy.setCurrentIndex(self.mixed_policy.findData(self._mixed_policies[False]))
        form.addRow(SelectableLabel('增强压缩'), self.preset)
        form.addRow(SelectableLabel('渲染分辨率'), dpi_row)
        form.addRow(SelectableLabel('混合页处理'), self.mixed_policy)
        for field in [self.mode,self.ocr_source,self.preset,self.dpi_row,self.mixed_policy]:
            form.labelForField(field).setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Expanding)
        preset_note='仅OCR固定保留原始图像；增强压缩仅调整增强后的显示图。'
        self.preset.setToolTip(preset_note);form.labelForField(self.preset).setToolTip(preset_note)
        for combo in [self.mode,self.ocr_source,self.preset,self.mixed_policy]:
            combo.currentIndexChanged.connect(self._changed)
        self.custom_dpi.toggled.connect(self._changed)
        self.dpi.valueChanged.connect(self._changed)
        self._refresh()

    def preferences(self):
        return dict(mode=self.mode.currentIndex(), ocr_source=self._enhanced_ocr_source,
                    preset=self._enhanced_preset, mixed_ai=self._mixed_policies[True],
                    mixed_original=self._mixed_policies[False], custom_dpi=self.custom_dpi.isChecked(),
                    dpi=self.dpi.value(), formats=list(self.export_formats))

    def restore(self, data):
        formats = data.get('formats')
        if isinstance(formats, list) and formats:
            selected = tuple(f for f in ('layered','text','txt','jsonl') if f in formats)
            if selected:
                self.export_formats = selected
        if data.get('ocr_source') in ('original','enhanced'):
            self._enhanced_ocr_source = data['ocr_source']
        if data.get('preset') in ('balanced','compact','lossless'):
            self._enhanced_preset = data['preset']
        if data.get('mixed_ai') in ('error','preserve','redo'):
            self._mixed_policies[True] = data['mixed_ai']
        if data.get('mixed_original') in ('error','preserve','redo'):
            self.mixed_policy.setCurrentIndex(self.mixed_policy.findData(data['mixed_original']))
        dpi = data.get('dpi')
        if type(dpi) is int and self.dpi.minimum() <= dpi <= self.dpi.maximum():
            self.dpi.setValue(dpi)
            self.custom_dpi.setChecked(data.get('custom_dpi') is True)
        if data.get('mode') == 1:
            self.mode.setCurrentIndex(1)

    def options(self) -> Options:
        enhanced = self.mode.currentIndex() != 0
        return Options(enhance='ai' if enhanced else 'none',
                       ocr_source=self.ocr_source.currentData() if enhanced else 'original',
                       naming='desktop', page_failure='degrade',export_formats=self.export_formats,
                       preset=self.preset.currentData() if enhanced else 'original', mixed_policy=self.mixed_policy.currentData(),
                       dpi=self.dpi.value() if self.custom_dpi.isChecked() else None)

    def _refresh(self):
        enhanced = self.mode.currentIndex()!=0
        if self._was_enhanced and self.preset.currentData() != 'original':
            self._enhanced_preset = self.preset.currentData()
        if self._was_enhanced:
            self._enhanced_ocr_source = self.ocr_source.currentData()
        source = self._enhanced_ocr_source if enhanced else 'original'
        self.ocr_source.blockSignals(True)
        self.ocr_source.setCurrentIndex(self.ocr_source.findData(source))
        self.ocr_source.blockSignals(False)
        self.ocr_source.setEnabled(enhanced)
        source_note = OCR_SOURCE_HELP[source] if enhanced else '仅 OCR 使用原始渲染图识别。'
        self.ocr_source.setToolTip(source_note)
        self.form.labelForField(self.ocr_source).setToolTip(source_note)
        desired = self._enhanced_preset if enhanced else 'original'
        self.preset.blockSignals(True)
        self.preset.setCurrentIndex(self.preset.findData(desired))
        self.preset.blockSignals(False)
        self.preset.setEnabled(enhanced)
        self.preset.model().item(0).setEnabled(not enhanced)
        self._mixed_policies[self._was_enhanced] = self.mixed_policy.currentData()
        policy = self._mixed_policies[enhanced]
        self.mixed_policy.blockSignals(True)
        self.mixed_policy.setCurrentIndex(self.mixed_policy.findData(policy))
        self.mixed_policy.blockSignals(False)
        self._was_enhanced = enhanced
        self.dpi.setEnabled(self.custom_dpi.isChecked())
        dpi_note=f'自动：基础渲染 {Options().render_dpi} DPI；'+('AI 输入按像素预算自动缩小或跳过；压缩仅调整显示图' if enhanced else 'DPI仅用于识别，保留PDF原图像编码与分辨率')
        for widget in [self.custom_dpi,self.dpi,self.dpi_row,self.form.labelForField(self.dpi_row)]:widget.setToolTip(dpi_note)
        policy_note={'error':'遇到混合或不可靠文字页时先停止，需明确选择处理方式。',
                                 'preserve':'保留原页；扫描正文可能仍不可搜索。',
                                 'redo':'整页重新识别。导出双层 PDF 时，原文字和矢量对象将被替换。'}[policy]
        if not enhanced and policy=='redo':
            policy_note='保留原图模式不能替换已有文字；请选择“保留这些页”，或选择增强后的重建模式。'
        self.mixed_policy.setToolTip(policy_note);self.form.labelForField(self.mixed_policy).setToolTip(policy_note)

    def _changed(self, *_):
        self._refresh()
        self.changed.emit()
