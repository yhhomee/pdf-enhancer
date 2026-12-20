"""Sequential desktop workflow for one or more documents."""
from dataclasses import replace
import stat
from pathlib import Path
import time
from PySide6.QtCore import QObject, QLocale, QStandardPaths, QTimer, QUrl, Qt, QEvent, QSize, QThreadPool, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QFormLayout,
    QSpinBox, QLineEdit, QPushButton, QFileDialog, QProgressBar, QGroupBox, QScrollArea,
    QMessageBox, QListWidget, QListWidgetItem, QCheckBox, QGridLayout, QStackedWidget, QListView, QFrame, QSizePolicy)
from pdf_enhancer.paths import cache_stats, clean_jobs, default_jobs_root, retention_days, save_retention_days
from .cleanup_dialog import CleanupDialog
from .controller import JobController
from .queue import QueueController
from .settings import ProcessingSettings, load_preferences, save_preferences
from .file_card import FileCard
from .file_settings import FileSettingsPage, file_values
from .controls import ElidedLabel, SelectableLabel
from .error_messages import error_message, result_issues, result_reason
from .theme import STYLE

STAGES = {'preflight':'正在检查文档', 'source_validation':'正在校验原始页面',
          'render':'正在渲染', 'enhancement':'正在增强', 'ocr':'正在识别',
          'textlayer':'正在写入文字层', 'encoding':'正在编码',
          'assemble':'正在组装整份 PDF，尚未交付', 'validate':'正在验证，尚未交付',
          'publish':'正在保存成品', 'reconcile':'正在核对输出'}
QUEUE_STATES = {'pending':'待处理', 'checking':'检查中', 'processing':'处理中', 'paused':'已暂停',
                'ok':'完成', 'failed':'失败', 'rejected':'检查未通过', 'cancelled':'已取消'}


def _duration(seconds):
    minutes, seconds = divmod(round(seconds), 60)
    return f'{minutes} 分 {seconds} 秒' if minutes else f'{seconds} 秒'


class _CacheSignals(QObject):
    """Workers retain this sender independently of the window's lifetime."""
    cleanup_finished = Signal(int, list)
    cache_size_ready = Signal(int, object, bool)


class MainWindow(QMainWindow):
    def __init__(self, *, controller=None, output_root=None):
        super().__init__()
        self.setWindowTitle('PDF 处理工具 · 本地 OCR')
        self.resize(1120,780);self.setMinimumSize(960,640);self.setStyleSheet(STYLE)
        self.controller=controller or JobController(self)
        self.preview_controller=JobController(self,session_root=self.controller.session_root/'previews',interpreter=self.controller.interpreter)
        self.preview_controller.completed.connect(self._preview_completed)
        self.queue=QueueController(self.controller,self)
        self._preview_queue=[];self._preview_active=None;self._card_items=[]
        self._queue_active=None;self.setAcceptDrops(True)
        self.last_result=None;self.close_when_done=False
        self._started_at=0;self._page_total=0;self._pages_done=0
        self._pause_started=None;self._estimated_duration=0
        canvas=QWidget();canvas.setObjectName('canvas')
        layout=QVBoxLayout(canvas);layout.setContentsMargins(30,26,30,26);layout.setSpacing(16)
        title=SelectableLabel('PDF 处理工具');title.setObjectName('title')
        self.start_button=QPushButton('开始处理');self.start_button.setObjectName('primary');self.start_button.setEnabled(False)
        self.start_button.clicked.connect(self._start_queue);self.queue_start=self.start_button
        header=QHBoxLayout();header.addWidget(title);header.addStretch();header.addWidget(self.start_button);layout.addLayout(header)
        subtitle=SelectableLabel('本地 OCR 与超分 · 保留原件 · 让文字可以搜索、选择与复制')
        subtitle.setObjectName('muted');subtitle.setWordWrap(True);layout.addWidget(subtitle)
        columns=QHBoxLayout();columns.setSpacing(20);layout.addLayout(columns,1)
        self.files_panel=QWidget();files_layout=QVBoxLayout(self.files_panel);files_layout.setContentsMargins(0,0,0,0);files_layout.setSpacing(12)
        columns.addWidget(self.files_panel,3)
        self.options_panel=QScrollArea();self.options_panel.setWidgetResizable(True);self.options_panel.setMinimumWidth(340)
        self.options_panel.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        options_body=QWidget();options_body.setObjectName('canvas');options_layout=QVBoxLayout(options_body);options_layout.setContentsMargins(0,0,0,0);options_layout.setSpacing(12)
        self.options_panel.setWidget(options_body);columns.addWidget(self.options_panel,2)
        self.ocr_group=QGroupBox('OCR 设置');self.ocr_group.setToolTip('作用于本批所有待处理文件')
        ocr_layout=QVBoxLayout(self.ocr_group)
        preferences=load_preferences()
        self.settings=ProcessingSettings()
        self.settings.restore(preferences)
        ocr_layout.addWidget(self.settings);options_layout.addWidget(self.ocr_group)
        self.file_drop_area=QFrame();self.file_drop_area.setObjectName('fileDropArea')
        file_area_layout=QVBoxLayout(self.file_drop_area);file_area_layout.setContentsMargins(12,12,12,12);file_area_layout.setSpacing(8)
        files_layout.addWidget(self.file_drop_area,1)
        heading=QHBoxLayout();label=SelectableLabel('添加文件');label.setStyleSheet('font-weight:600;font-size:14px;')
        self.clear_files=QPushButton('清除');self.clear_files.clicked.connect(self._clear_files)
        heading.addWidget(label);heading.addStretch();heading.addWidget(self.clear_files);file_area_layout.addLayout(heading)
        self.drop_zone=QPushButton('点击选择 PDF，或拖拽到这里\n支持多份文件，分别设置处理范围')
        self.drop_zone.setObjectName('dropZone');self.drop_zone.setMinimumHeight(84)
        self.drop_zone.clicked.connect(self._choose_queue_sources);file_area_layout.addWidget(self.drop_zone)
        self.choose_source=self.queue_add=self.drop_zone
        # The source label is retained for direct single-document integrations.
        self.source_path=QLineEdit(self);self.source_path.hide()
        self.queue_remove=QPushButton(self);self.queue_remove.hide()
        self.queue_list=QListWidget();self.queue_list.setSpacing(5)
        self.queue_list.setResizeMode(QListView.ResizeMode.Adjust)
        self.queue_list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.queue_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.queue_list.setMinimumHeight(90)
        self.queue_list.viewport().installEventFilter(self)
        self.queue_list.currentRowChanged.connect(self._queue_selection_changed)
        file_area_layout.addWidget(self.queue_list,1)
        self.queue_summary=SelectableLabel('添加 PDF 后自动检查文档。');self.queue_summary.setObjectName('muted');self.queue_summary.setWordWrap(True)
        file_area_layout.addWidget(self.queue_summary)
        self.scope_note=SelectableLabel('完整文档仅适用于双层 PDF；其他格式仅包含选中页。')
        self.scope_note.setObjectName('muted');self.scope_note.setWordWrap(True);file_area_layout.addWidget(self.scope_note)
        formats_group=QGroupBox('保存类型');format_layout=QVBoxLayout(formats_group);format_row=QGridLayout()
        self.formats={}
        for index,(name,label) in enumerate([('layered','双层 PDF'),('text','纯文本 PDF'),('txt','TXT'),('jsonl','JSONL')]):
            box=QCheckBox(label);box.setChecked(name in self.settings.export_formats);self.formats[name]=box
            box.toggled.connect(self._formats_changed);format_row.addWidget(box,index//2,index%2)
        format_layout.addLayout(format_row)
        note=SelectableLabel('各保存类型可独立选择；纯文本 PDF 按原页位置显示文字。');note.setWordWrap(True);note.setObjectName('muted')
        format_layout.addWidget(note);options_layout.addWidget(formats_group)
        output_group=QGroupBox('保存位置与缓存')
        storage_layout=QVBoxLayout(output_group)
        output_layout=QHBoxLayout()
        storage_layout.addLayout(output_layout)
        self.output_path=QLineEdit();self.output_path.setReadOnly(True)
        documents=QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
        saved=preferences.get('output')
        if output_root is None and isinstance(saved,str) and '\0' not in saved:
            folder=Path(saved)
            if folder.is_absolute() and self._folder_available(folder):
                output_root=folder
        self.output_path.setText(str(output_root or Path(documents or Path.home())/'PDF Enhancer'))
        self._initial_preferences=self._preferences()
        self.choose_output=QPushButton('选择…');self.choose_output.clicked.connect(self._choose_output)
        output_layout.addWidget(self.output_path,1);output_layout.addWidget(self.choose_output);options_layout.addWidget(output_group)
        cache_info=QWidget()
        cache_row=QHBoxLayout(cache_info);cache_row.setContentsMargins(0,0,0,0);cache_row.setSpacing(6)
        self.retention_days=QSpinBox()
        self.retention_days.setObjectName('retentionDaysInput')
        self.retention_days.setRange(1,3650)
        self.retention_days.setSuffix(' 天')
        self.retention_days.setValue(retention_days())
        self.retention_days.setKeyboardTracking(False)
        self.retention_days.setToolTip('开始处理时自动清理超过保留天数的空闲任务缓存和运行记录')
        self.retention_days.valueChanged.connect(self._save_retention)
        self.cache_size=SelectableLabel('统计中…')
        self.cache_size.setObjectName('muted')
        self.cache_size.setToolTip('任务目录内的文件总大小，含 OCR 缓存、运行记录和交付校验记录，不计 Finder 的 .DS_Store。点击“清理”查看可释放的大小。')
        self._size_revision=0
        self._cache_signals=_CacheSignals()
        self._cache_signals.cache_size_ready.connect(self._show_cache_size)
        self.clean_now=QPushButton('清理')
        self.clean_now.setObjectName('rowButton')
        self.clean_now.clicked.connect(self._preview_cleanup)
        self.cleanup_dialog=CleanupDialog(self)
        self.cleanup_dialog.confirm.clicked.connect(self._clean_cache)
        self.view_cache=QPushButton('查看缓存')
        self.view_cache.setObjectName('rowButton')
        self.view_cache.clicked.connect(self._open_cache)
        self._cache_signals.cleanup_finished.connect(self._cleanup_done)
        self._cleanup_preview=None
        self._close_after_cleanup=False
        self._cleaning=False
        cache_row.addWidget(SelectableLabel('缓存保留'))
        cache_row.addWidget(self.retention_days)
        cache_row.addWidget(self.cache_size)
        cache_actions=QHBoxLayout();cache_actions.setSpacing(5)
        cache_actions.addStretch()
        cache_actions.addWidget(self.clean_now)
        cache_actions.addWidget(self.view_cache)
        cache_form=QFormLayout()
        cache_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        cache_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        cache_form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter)
        cache_form.addRow(cache_info,cache_actions)
        self.cleanup_note=SelectableLabel()
        self.cleanup_note.setObjectName('muted')
        self.cleanup_note.setWordWrap(True)
        self.cleanup_note.hide()
        storage_layout.addLayout(cache_form)
        storage_layout.addWidget(self.cleanup_note)
        options_layout.addStretch()
        run_group=QGroupBox('处理状态');self.run_group=run_group;run_group.setObjectName('runStatus')
        run_group.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Maximum)
        run_layout=QVBoxLayout(run_group);run_layout.setSpacing(6)
        self.status=SelectableLabel('添加文件以开始');self.status.setWordWrap(True)
        self.progress_label=SelectableLabel('尚未开始');self.progress_label.setWordWrap(True);self.progress_label.setObjectName('muted')
        self.progress=QProgressBar();self.progress.setTextVisible(False);self.progress.setRange(0,1);self.progress.setValue(0)
        status_text=QVBoxLayout();status_text.setSpacing(2);status_text.addWidget(self.status);status_text.addWidget(self.progress_label)
        run_layout.addLayout(status_text);run_layout.addWidget(self.progress)
        controls=QHBoxLayout()
        self.pause_button=QPushButton('暂停');self.pause_button.setEnabled(False);self.pause_button.clicked.connect(self._toggle_pause)
        self.cancel_button=QPushButton('取消');self.cancel_button.setEnabled(False);self.cancel_button.clicked.connect(self._cancel)
        controls.addStretch();controls.addWidget(self.pause_button);controls.addWidget(self.cancel_button)
        self.revoke_close=QPushButton('取消“任务结束后退出”');self.revoke_close.hide();self.revoke_close.clicked.connect(self._revoke_close)
        run_layout.addWidget(self.revoke_close)
        self.result_label=SelectableLabel();self.result_label.setWordWrap(True);self.result_label.setAlignment(Qt.AlignmentFlag.AlignTop|Qt.AlignmentFlag.AlignLeft)
        self.result_label.setObjectName('resultMessage')
        self.result_messages=QScrollArea();self.result_messages.setWidgetResizable(True)
        self.result_messages.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.result_messages.setMinimumHeight(32);self.result_messages.setMaximumHeight(80)
        self.result_messages.setWidget(self.result_label);run_layout.addWidget(self.result_messages)
        self.result_messages.hide();self.result_messages.viewport().installEventFilter(self)
        self.result_path=ElidedLabel();self.result_path.setObjectName('muted');self.result_path.hide();run_layout.addWidget(self.result_path)
        self.result_actions=QWidget();results=QHBoxLayout(self.result_actions);results.setContentsMargins(0,0,0,0)
        results.addStretch();self.open_folder=QPushButton('文件夹');self.open_folder.setEnabled(False)
        self.open_folder.clicked.connect(self._open_folder);results.addWidget(self.open_folder)
        controls.addWidget(self.result_actions);run_layout.addLayout(controls);files_layout.addWidget(run_group)
        run_group.hide()
        self.main_page=canvas;self.file_settings=FileSettingsPage();self.file_settings.setObjectName('canvas')
        self.file_settings.saved.connect(self._save_file_settings);self.file_settings.dismissed.connect(self._show_main)
        self.page_stack=QStackedWidget();self.page_stack.addWidget(self.main_page);self.page_stack.addWidget(self.file_settings)
        self.setCentralWidget(self.page_stack);self._editor_scroll=0
        self.settings.changed.connect(self._settings_changed)
        self.controller.busy_changed.connect(self._busy_changed);self.controller.completed.connect(self._completed)
        self.controller.event.connect(self._event)
        self.controller.control_changed.connect(self._controls_changed)
        self.queue.changed.connect(self._queue_changed)
        self.queue.busy_changed.connect(lambda busy:self._busy_changed(self.controller.busy))
        self.queue.finished.connect(self._queue_finished)
        self._timer=QTimer(self);self._timer.setInterval(250);self._timer.timeout.connect(self._update_elapsed)
        self._queue_changed()
        self._refresh_cache_size()

    def _refresh_cache_size(self, *, preview=False):
        self._size_revision+=1
        revision=self._size_revision
        signals=self._cache_signals
        def measure():
            try:
                result=cache_stats()
            except OSError:
                result=None
            signals.cache_size_ready.emit(revision,result,preview)
        QThreadPool.globalInstance().start(measure)

    def _show_cache_size(self, revision, result, preview):
        if revision!=self._size_revision:return
        dialog=self.cleanup_dialog
        if result is None or (result.skipped and not result.documents):
            self.cache_size.setText('无法统计')
            if preview and dialog.isVisible():
                dialog.message('无法统计本机缓存','请检查缓存目录和访问权限后重试。')
            return
        def formatted_size(size):
            return f'{size} B' if size<1000 else QLocale.c().formattedDataSize(size,1,QLocale.DataSizeFormat.DataSizeSIFormat)
        text=formatted_size(result.total_bytes)
        self.cache_size.setText(text+'（部分）' if result.skipped else text)
        if not preview or not dialog.isVisible():return
        summary=f'{result.documents} 份文档的缓存，共 {result.files} 个文件，占用 {formatted_size(result.size_bytes)}'
        if not result.documents and not result.remnants:
            dialog.message('暂无可清理的缓存',summary)
            return
        self._cleanup_preview=result
        skipped=f'\n另有 {result.skipped} 份文档无法完整统计，本次将跳过。' if result.skipped else ''
        if result.files:
            detail='确认清除 OCR 缓存、运行记录和交付校验记录吗？\n再次处理这些文档时需要重新识别。'
        else:
            summary=f'清理 {result.documents} 份文档的空缓存目录？' if result.documents else '清理缓存目录中的残留项？'
            detail='将移除空锁文件、空目录和 Finder 生成的 .DS_Store。'
        dialog.message(summary,detail+'\n本机设置、原件和已导出的成品都会保留。'+skipped,confirm=True)

    def _save_retention(self, days):
        try:
            save_retention_days(days)
            self.cleanup_note.hide()
        except OSError as exc:
            self.retention_days.blockSignals(True)
            self.retention_days.setValue(retention_days())
            self.retention_days.blockSignals(False)
            self.cleanup_note.setText(f'无法保存保留天数：{exc}')
            self.cleanup_note.show()

    def _open_cache(self):
        folder=default_jobs_root()
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            QMessageBox.information(self,'无法打开缓存目录',f'请检查目录路径和访问权限。\n{folder}')
            return
        self.open_local(folder)

    def _preview_cleanup(self):
        self._cleanup_preview=None
        self.cleanup_dialog.message('正在统计本机缓存…',cancel=True)
        self.cleanup_dialog.open()
        self._refresh_cache_size(preview=True)

    def _clean_cache(self):
        preview=self._cleanup_preview
        if preview is None:return
        self._cleanup_preview=None
        self._cleaning=True
        self._update_start()
        self.cleanup_dialog.message('正在清理本机缓存…',busy=True)
        signals=self._cache_signals
        QThreadPool.globalInstance().start(lambda: signals.cleanup_finished.emit(*clean_jobs(0,preview=preview)))

    def _cleanup_done(self, count, warnings):
        self._cleaning=False
        if self._close_after_cleanup:
            self._close_after_cleanup=False
            self.cleanup_dialog.accept()
            self.close()
            return
        self._refresh_cache_size()
        summary=f'已清理 {count} 份文档的缓存。' if count else '缓存清理结束。'
        self.cleanup_dialog.message(summary,'\n'.join(warnings))
        self._update_start()

    def _open_file_settings(self,item):
        if self.queue.busy or self.controller.busy or not any(i is item for i in self.queue.items):return
        self.queue_list.setCurrentRow(next(index for index,current in enumerate(self.queue.items) if current is item))
        self._editor_scroll=self.queue_list.verticalScrollBar().value()
        self.file_settings.load(item);self.page_stack.setCurrentWidget(self.file_settings);self._update_start()

    def _show_main(self):
        self.page_stack.setCurrentWidget(self.main_page);self.file_settings.item=None
        self.queue_list.verticalScrollBar().setValue(self._editor_scroll);self._update_start()

    def _save_file_settings(self,item,values):
        if self.queue.busy or self.controller.busy or item.status!='pending' or not any(i is item for i in self.queue.items):return
        changed=file_values(item)!=values
        self._show_main()
        if changed:self._file_settings_changed(item,values)

    def _formats_changed(self,*_):
        self.settings.export_formats=tuple(name for name,box in self.formats.items() if box.isChecked())
        self._settings_changed();self._update_start()

    def _clear_files(self):
        if self.queue.busy or self.controller.busy:return
        self.queue.items.clear();self._preview_queue.clear()
        self._queue_active=None;self.source_path.clear()
        self._pages_done=0;self._page_total=0;self.progress.setRange(0,1);self.progress.setValue(0)
        self.progress_label.setText('尚未开始');self.status.setText('添加文件以开始')
        self._clear_result();self.run_group.hide();self.queue.changed.emit()

    def _file_settings_changed(self,item,settings):
        if self.queue.busy:return
        item.settings=settings;self._schedule_preview(item)

    def _schedule_preview(self,item):
        item.revision+=1;item.inspection=None
        self._preview_queue.append((item,item.revision))
        self._clear_result();self._queue_changed()
        QTimer.singleShot(80,self._advance_preview)

    def _advance_preview(self):
        if self.queue.busy or self.controller.busy or self.preview_controller.busy:return
        while self._preview_queue:
            item,revision=self._preview_queue.pop(0)
            if not any(i is item for i in self.queue.items) or item.revision!=revision or item.status!='pending':continue
            self._preview_active=(item,revision)
            try:self.preview_controller.inspect(item.source,replace(self.settings.options(),**item.settings))
            except (OSError,ValueError) as exc:
                self._preview_completed({'status':'failed','error':str(exc),'action':'inspect'})
            return
        self._update_start()

    def _preview_completed(self,result):
        active=self._preview_active;self._preview_active=None
        if active is not None:
            item,revision=active
            if any(i is item for i in self.queue.items) and item.revision==revision and item.status=='pending':
                item.inspection=result;self._queue_changed()
        QTimer.singleShot(0,self._advance_preview)

    def _retry_item(self,item):
        retried=self.queue.retry(item)
        if retried is not None:self._schedule_preview(retried)

    def _choose_queue_sources(self):
        values,_=QFileDialog.getOpenFileNames(self,'添加 PDF 到队列','','PDF 文件 (*.pdf)')
        self.add_sources([Path(value) for value in values])

    def add_sources(self, paths):
        previous={id(i) for i in self.queue.items}
        added=self.queue.add(paths)
        if added:
            self.source_path.setText('；'.join(str(i.source) for i in self.queue.items if i.status=='pending'))
            self._pages_done=0;self._page_total=0;self.progress.setRange(0,1);self.progress.setValue(0)
            self.progress_label.setText('尚未开始');self.status.setText('等待文档检查')
            for item in self.queue.items:
                if id(item) not in previous:self._schedule_preview(item)
            self.run_group.hide()
        return added

    def _drop_sources(self, mime):
        if self.queue.busy or self.controller.busy:
            return []
        return [Path(url.toLocalFile()) for url in mime.urls()
                if url.isLocalFile() and Path(url.toLocalFile()).suffix.lower()=='.pdf' and Path(url.toLocalFile()).is_file()]

    def dragEnterEvent(self, event):
        if self._drop_sources(event.mimeData()):event.acceptProposedAction()
        else:event.ignore()

    def dropEvent(self, event):
        paths=self._drop_sources(event.mimeData())
        if paths:
            self.add_sources(paths);event.acceptProposedAction()
        else:event.ignore()

    def _start_queue(self):
        if self.page_stack.currentWidget() is not self.main_page:return
        self._clear_result()
        if self.queue.start(self.settings.options(),Path(self.output_path.text())):self.run_group.show()

    def _queue_changed(self):
        scroll_position=self.queue_list.verticalScrollBar().value()
        has_files=bool(self.queue.items)
        self.queue_list.setVisible(has_files);self.queue_summary.setVisible(has_files)
        if self.drop_zone.property('hasFiles')!=has_files:
            self.drop_zone.setProperty('hasFiles',has_files)
            self.drop_zone.setText('＋ 添加 PDF，或继续拖拽到框内' if has_files else '点击选择 PDF，或拖拽到这里\n支持多份文件，分别设置处理范围')
            self.drop_zone.setMinimumHeight(36 if has_files else 100)
            self.drop_zone.setMaximumHeight(48 if has_files else self.file_drop_area.maximumHeight())
            self.drop_zone.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed if has_files else QSizePolicy.Policy.Expanding)
            self.drop_zone.style().unpolish(self.drop_zone);self.drop_zone.style().polish(self.drop_zone)
        selected=self.queue_list.currentRow();active=self.queue.active
        if active is not None and active is not self._queue_active:
            self._queue_active=active;selected=self.queue.items.index(active)
            self._clear_result();self._pages_done=0;self._page_total=0
            self.progress.setRange(0,0);self.status.setText('正在检查：'+active.source.name)
            self._started_at=time.monotonic();self._pause_started=None;self._estimated_duration=0
            self._update_elapsed()
        if [id(i) for i in self._card_items] != [id(i) for i in self.queue.items]:
            self.queue_list.blockSignals(True);self.queue_list.clear()
            self._card_items=list(self.queue.items)
            for item in self.queue.items:
                row=QListWidgetItem();self.queue_list.addItem(row)
                card=FileCard(item)
                card.selected.connect(lambda row=row: self.queue_list.setCurrentItem(row))
                card.settings_requested.connect(lambda item=item:self._open_file_settings(item))
                card.remove_requested.connect(lambda item=item:self.queue.remove(next(index for index,current in enumerate(self.queue.items) if current is item)))
                card.retry_requested.connect(lambda item=item:self._retry_item(item))
                self.queue_list.setItemWidget(row,card)
            self.queue_list.blockSignals(False)
        for index,item in enumerate(self.queue.items):
            row=self.queue_list.item(index);card=self.queue_list.itemWidget(row)
            card.refresh(self.queue.busy or self.controller.busy)
        self._resize_file_rows()
        if self.queue.items:self.queue_list.setCurrentRow(max(0,min(selected,len(self.queue.items)-1)))
        self.queue_list.verticalScrollBar().setValue(scroll_position)
        pending=sum(i.status=='pending' for i in self.queue.items)
        if self.queue.busy and self.queue.batch:
            prefix='本批第' if active is not None else '本批已处理'
            self.queue_summary.setText(f'{prefix} {self.queue.position} / {len(self.queue.batch)} 份 · 待处理 {pending} 份')
        else:
            self.queue_summary.setText(f'共 {len(self.queue.items)} 份 · 待处理 {pending} 份 · 每份独立参数，按顺序保存结果。')
        self.scope_note.setVisible(any(i.settings.get('output_scope')=='complete' for i in self.queue.items))
        self._queue_selection_changed(self.queue_list.currentRow());self._update_start();self._controls_changed(self.controller.control_state)

    def eventFilter(self,watched,event):
        if watched is self.queue_list.viewport() and event.type()==QEvent.Type.Resize:
            QTimer.singleShot(0,self._resize_file_rows)
        if hasattr(self,'result_messages') and watched is self.result_messages.viewport() and event.type()==QEvent.Type.Resize:
            QTimer.singleShot(0,self._refresh_result_messages)
        return super().eventFilter(watched,event)

    def _refresh_result_messages(self):
        visible=bool(self.result_label.text())
        self.result_messages.setVisible(visible)
        if visible:
            height=self.result_label.heightForWidth(max(1,self.result_messages.viewport().width()))
            self.result_messages.setFixedHeight(min(80,max(32,height)))

    def _resize_file_rows(self):
        width=max(1,self.queue_list.viewport().width()-2*self.queue_list.spacing())
        for index in range(self.queue_list.count()):
            row=self.queue_list.item(index);card=self.queue_list.itemWidget(row)
            if card is not None:row.setSizeHint(QSize(0,max(48,card.layout().totalHeightForWidth(width))))
        self.queue_list.doItemsLayout()

    def _queue_selection_changed(self, row):
        if not 0<=row<len(self.queue.items):return
        item=self.queue.items[row]
        if item.result is not None:
            self._present_result(item.result)
        else:
            if not self.queue.busy and not self.controller.busy and item.options is None:self.run_group.hide()
            self._clear_result()
        self.queue_remove.setEnabled(not self.queue.busy and not self.controller.busy and item.status=='pending')

    def _queue_finished(self, counts):
        self._refresh_cache_size()
        self.status.setText(f"队列结束 · 完成 {counts['ok']} · 失败 {counts['failed']} · 检查未通过 {counts['rejected']} · 取消 {counts['cancelled']}")
        self._update_start()
        if self.close_when_done:QTimer.singleShot(0,self.close)

    def _toggle_pause(self):
        target=self.queue if self.queue.busy else self.controller
        paused=self.queue.paused if self.queue.busy else self.controller.control_state in {'paused','pause_requested'}
        target.resume() if paused else target.pause()

    def _cancel(self):
        (self.queue if self.queue.busy else self.controller).cancel()

    def _controls_changed(self, state):
        active=self.queue.busy or (self.controller.busy and self.controller.action=='process')
        cancelling=self.queue.cancelling if self.queue.busy else state=='cancel_requested'
        paused=self.queue.paused if self.queue.busy else state in {'paused','pause_requested'}
        self.pause_button.setText('继续' if paused else '暂停')
        self.pause_button.setEnabled(active and not cancelling and (self.queue.busy or state!='publishing'))
        self.cancel_button.setText('取消队列' if self.queue.busy else '取消')
        self.cancel_button.setEnabled(active and not cancelling and (self.queue.busy or state!='publishing'))
        if active:
            if paused or cancelling or self._pause_started is not None:self._update_elapsed()
            if cancelling:self.status.setText('正在取消，等待当前阶段结束；发布已开始的成品会继续保存。')
            elif state=='paused':self.status.setText('已暂停；可继续或取消。')
            elif state=='pause_requested':self.status.setText('已请求暂停，等待当前识别、增强或校验结束。')
            elif self.queue.busy and paused and not self.controller.busy:self.status.setText('队列已暂停；可继续或取消。')

    def select_source(self, path: Path):
        # Compatibility entry point. Both direct and interactive selection use the queue.
        if self.queue.busy or self.controller.busy:return
        source=Path(path).expanduser().resolve()
        for item in self.queue.items:
            if item.source==source and item.status=='pending':
                self._schedule_preview(item)
                return
        self.add_sources([source])

    def _choose_output(self):
        value=QFileDialog.getExistingDirectory(self,'选择输出根目录',self.output_path.text())
        if value:self.set_output_root(Path(value))

    def set_output_root(self, path: Path):
        if self.queue.busy or (self.controller.busy and self.controller.action!='inspect'):return
        self.output_path.setText(str(Path(path).expanduser().absolute()))
        self._clear_result();self._update_start()

    def _clear_result(self):
        self.last_result=None
        self.open_folder.setEnabled(False)
        self.result_label.clear();self.result_messages.hide()
        self.result_path.setText('');self.result_path.setToolTip('');self.result_path.hide()

    def _settings_changed(self):
        self._clear_result()
        for item in self.queue.items:
            if item.status=='pending':self._schedule_preview(item)

    def _busy_changed(self, busy: bool):
        processing=self.queue.busy or (busy and self.controller.action!='inspect')
        self.settings.setEnabled(not processing)
        self.choose_source.setEnabled(not processing);self.choose_output.setEnabled(not processing)
        self.queue_add.setEnabled(not self.queue.busy and not busy)
        self.start_button.setEnabled(False)
        if busy or self.queue.busy:
            if not self._timer.isActive():self._started_at=time.monotonic();self._timer.start()
        else:
            self._timer.stop()
        self._update_start();self._controls_changed(self.controller.control_state)

    def _update_start(self):
        idle=not self.queue.busy and not self.controller.busy
        formats=any(box.isChecked() for box in self.formats.values())
        pending=[i for i in self.queue.items if i.status=='pending']
        ready=(bool(pending) and all(i.inspection is not None for i in pending) and
               any(i.inspection.get('status')=='ok' and i.inspection.get('admission',{}).get('allowed') for i in pending) and
               not self.preview_controller.busy)
        self.clean_now.setEnabled(idle and not self._cleaning)
        self.retention_days.setEnabled(idle and not self._cleaning)
        self.start_button.setEnabled(idle and not self._cleaning and ready and formats and bool(self.output_path.text()) and self.page_stack.currentWidget() is self.main_page)
        self.clear_files.setEnabled(idle)
        for box in self.formats.values():box.setEnabled(idle)
        for index in range(self.queue_list.count()):self.queue_list.itemWidget(self.queue_list.item(index)).refresh(not idle)

    def _completed(self, result):
        # Direct worker clients still use the same result view as queue entries.
        if not self.queue.busy and result['action']=='process':
            self._refresh_cache_size()
            self._present_result(result)
            if self.close_when_done:QTimer.singleShot(0,self.close)

    def _present_result(self, result):
        self.run_group.show()
        self.last_result=result
        self.open_folder.setEnabled(False)
        self.result_path.setText('');self.result_path.setToolTip('');self.result_path.hide()
        if result['status']=='ok':
            report=result['report'];warnings=report.get('warnings',[])
            notes=[]
            degraded=set(report.get('degraded_pages', []))
            layered=any(a.get('format')=='layered' for a in report['artifacts'])
            for page in report['pages']:
                n=page['page']
                if n in degraded:
                    stage=STAGES.get(page['stage'],'处理页面').removeprefix('正在')
                    outcome='已保留原页面，未添加可搜索文字' if layered else '已保留页序，该页文字为空'
                    notes.append(f'第 {n} 页处理失败（{stage}），{outcome}。')
            warnings=[w for w in warnings if not w.endswith('页处理失败，未生成新的识别文字。')]
            fallback=[p['page'] for p in report['pages'] if p['page'] not in degraded and p.get('enhancement',{}).get('fallback')=='original'
                      and p['enhancement'].get('status')!='skipped']
            if fallback:
                dpi=report.get('render_dpi')
                render=f'{dpi} DPI 渲染图' if dpi is not None else '基础渲染图'
                notes.append(f'AI 未成功，已使用{render}：第 '+', '.join(map(str,fallback))+' 页。')
            blank=[p['page'] for p in report['pages'] if p['page'] not in degraded and p.get('ocr_status')=='no_text']
            if blank:notes.append('未识别到文字：第 '+', '.join(map(str,blank))+' 页。')
            preserved=[p['page'] for p in report['pages'] if p['page'] not in degraded and p.get('selected',True) and p['action']=='preserve' and p['kind']!='native_text']
            if preserved:notes.append('已保留混合页，扫描正文可能不可搜索：第 '+', '.join(map(str,preserved))+' 页。')
            if result.get('recovered'):notes.append('结束通信异常，已核对完整成品；诊断保留。')
            artifacts=report['artifacts']
            folder=Path(artifacts[0]['path']).parent
            sizes=[]
            for artifact in artifacts:
                path=Path(artifact['path'])
                try:
                    info=path.stat()
                    if stat.S_ISREG(info.st_mode):
                        sizes.append(info.st_size)
                    else:
                        notes.append(f'{path.name}：原路径已不是文件。')
                except FileNotFoundError:
                    notes.append(f'{path.name}：成品已移动或删除。')
                except OSError:
                    notes.append(f'{path.name}：无法读取，请检查路径和权限。')
            self.status.setText('完成，有提示' if warnings or notes else '完成')
            summary=f"{len(artifacts)} 份成品"
            if len(sizes)!=len(artifacts):
                summary+=f'（可读取 {len(sizes)} 份）'
            if sizes:summary+=f' · {sum(sizes)/1_000_000:.3f} MB'
            self.result_label.setText(summary+f" · 用时 {report['elapsed_seconds']:.1f} 秒"+('\n'+'\n'.join(notes+warnings) if notes or warnings else ''))
            self.result_path.setText(str(folder));self.result_path.setToolTip(str(folder));self.result_path.show()
            self.open_folder.setEnabled(self._folder_available(folder))
            count=report['selected_page_count'];self.progress.setRange(0,max(1,count));self.progress.setValue(count)
            self.progress_label.setText(f'已完成 {count} / {count} 选中页，成品已交付')
        elif result['status']=='cancelled':
            self.status.setText('已取消')
            self.progress_label.setText('未交付成品')
            self.result_label.setText('已在安全边界取消；没有发布本次成品，缓存与诊断记录保留。')
        else:
            self.status.setText('处理未完成')
            self.progress_label.setText('未交付成品')
            reason=result_reason(result)
            detail='' if result_issues(result) else '\n技术细节：'+result.get('error','未知错误')
            self.result_label.setText(reason+detail+'\n诊断记录：'+result.get('diagnostic_directory',''))
            self.progress.setRange(0,max(1,self._page_total));self.progress.setValue(self._pages_done)
        row=self.queue_list.currentRow()
        if 0<=row<len(self.queue.items) and self.queue.items[row].result is result:
            self.result_label.setText('所选文件：'+self.queue.items[row].source.name+'\n'+self.result_label.text())
        self._refresh_result_messages()

    def _event(self, event):
        kind=event['type'];count=event.get('selected_page_count') or event.get('page_count',0)
        if count:self._page_total=count
        if kind=='stage_started':
            stage=event['stage'];page=event.get('page')
            if not page:self._estimated_duration=0
            self.status.setText((f'第 {page} 页：' if page else '')+STAGES.get(stage,stage))
            if not page:self.progress.setRange(0,0)
        elif kind=='page_done':
            self._pages_done=event.get('completed_page_count',self._pages_done+1);self.progress.setRange(0,max(1,self._page_total));self.progress.setValue(self._pages_done)
        if kind!='finished':self._update_elapsed(page_done=kind=='page_done')
        if self.controller.control_state in {'paused','pause_requested','cancel_requested'}:
            self._controls_changed(self.controller.control_state)

    def _update_elapsed(self, *, page_done=False):
        if self.controller.busy or self.queue.busy:
            now=time.monotonic()
            if self.queue.paused:
                if self._pause_started is None:self._pause_started=now
                now=self._pause_started
            elif self._pause_started is not None:
                self._started_at+=now-self._pause_started
                self._pause_started=None
            elapsed=now-self._started_at
            done=self._pages_done
            label=f'已完成 {done} / {self._page_total} 页 · 已用时 {_duration(elapsed)}'
            if page_done:
                self._estimated_duration=elapsed*self._page_total/done if 2<=done<self._page_total and elapsed>=1 else 0
            remaining=round(self._estimated_duration-elapsed)
            if remaining>0 and not self.queue.paused and not self.queue.cancelling:
                label+=f' · 本文件预计剩余 {_duration(remaining)}'
            self.progress_label.setText(label)

    def _open_folder(self):
        if not self.last_result or self.last_result['status']!='ok':return
        folder=Path(self.last_result['report']['artifacts'][0]['path']).parent
        if not self._folder_available(folder):
            self._present_result(self.last_result)
            return
        self.open_local(folder)

    @staticmethod
    def _folder_available(folder):
        try:
            return folder.is_dir()
        except OSError:
            return False

    def open_local(self, path: Path):
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).absolute()))):
            QMessageBox.information(self,'无法打开文件','请使用系统文件管理器打开：\n'+str(path))

    def defer_close(self):
        self.close_when_done=True;self.revoke_close.show()
        if self.queue.busy and self.queue.paused:self.queue.resume()
        elif self.controller.control_state in {'paused','pause_requested'}:self.controller.resume()
        if not self.controller.busy and not self.queue.busy:QTimer.singleShot(0,self.close)

    def cancel_and_close(self):
        self.close_when_done=True;self.revoke_close.show()
        self._cancel()
        if not self.controller.busy and not self.queue.busy:QTimer.singleShot(0,self.close)

    def _revoke_close(self):
        self.close_when_done=False;self.revoke_close.hide()

    def _preferences(self):
        return dict(self.settings.preferences(),output=self.output_path.text())

    def closeEvent(self, event):
        if self._cleaning:
            event.ignore()
            self._close_after_cleanup=True
            return
        if not self.controller.busy and not self.queue.busy:
            self._preview_queue.clear()
            if self.preview_controller.busy:
                event.ignore();self.preview_controller.cancel();self.preview_controller.completed.connect(lambda result:self.close());return
            preferences=self._preferences()
            if not preferences['formats']:
                preferences['formats']=self._initial_preferences['formats']
            if preferences!=self._initial_preferences:
                try:
                    save_preferences(preferences)
                    self._initial_preferences=preferences
                except OSError as exc:
                    QMessageBox.warning(self,'设置未保存',f'无法保存本机设置：{exc}')
            event.accept();return
        event.ignore()
        box=QMessageBox(self);box.setWindowTitle('任务尚未结束')
        box.setText('暂停／取消需等待当前阶段安全结束。发布已开始的成品会继续保存，窗口会等待子进程清理后退出。')
        box.addButton('返回窗口',QMessageBox.ButtonRole.RejectRole)
        finish=box.addButton('队列／任务结束后退出',QMessageBox.ButtonRole.AcceptRole)
        cancel=box.addButton('取消队列／任务后退出',QMessageBox.ButtonRole.DestructiveRole)
        box.exec()
        if box.clickedButton() is finish:self.defer_close()
        elif box.clickedButton() is cancel:self.cancel_and_close()
