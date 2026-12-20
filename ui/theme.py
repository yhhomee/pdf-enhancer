"""Shared desktop colors and control styling; platform fonts remain native."""
STYLE = '''
QMainWindow, QWidget#canvas { background: #f4f5f8; color: #202637; }
QLabel { color: #30394a; }
QLabel#title { font-size: 27px; font-weight: 700; color: #172134; }
QLabel#muted { color: #788293; font-size: 12px; }
QLabel#fieldError { color: #b42e3b; }
QLabel#resultMessage { background: white; }
QLabel#sectionTitle { font-weight: 600; }
QFrame#fileDropArea { background: white; border: 1px dashed #a8bde0; border-radius: 12px; }
QGroupBox, QFrame#fileCard { background: white; border: 1px solid #e2e6ee; border-radius: 12px; }
QGroupBox { margin-top: 12px; padding: 18px 12px 10px; font-weight: 600; }
QGroupBox#runStatus { padding: 10px 10px 6px; }
QGroupBox::title { subcontrol-origin: margin; left: 14px; padding: 0 6px; }
QLineEdit, QComboBox, QSpinBox { background: white; border: 1px solid #dce2eb; border-radius: 7px; padding: 7px 10px; min-height: 20px; }
QSpinBox#dpiInput, QSpinBox#retentionDaysInput { padding: 3px 8px; min-height: 18px; }
QSpinBox#dpiInput QLineEdit, QSpinBox#retentionDaysInput QLineEdit { border: none; padding: 0; min-height: 18px; }
QLineEdit:focus, QComboBox:focus { border-color: #487df0; }
QComboBox { color: #334155; padding-right: 32px; }
QComboBox::drop-down { subcontrol-origin: padding; subcontrol-position: top right; width: 28px; border: none; }
QComboBox QAbstractItemView { background: white; color: #334155; border: 1px solid #dce2eb; padding: 4px; outline: none; selection-background-color: #e8efff; selection-color: #1e40af; }
QComboBox QAbstractItemView::item { min-height: 28px; padding: 6px 10px; border: none; }
QComboBox QAbstractItemView::item:hover, QComboBox QAbstractItemView::item:selected { background: #e8efff; color: #1e40af; }
QPushButton { background: white; border: 1px solid #dce2eb; border-radius: 8px; padding: 8px 16px; color: #334155; }
QPushButton:hover { border-color: #5b88eb; background: #f0f5ff; }
QPushButton:disabled { color: #9ba5b5; background: #f1f3f6; border-color: #e7eaf0; }
QPushButton#primary { background: #3478f6; color: white; border-color: #3478f6; font-weight: 600; min-height: 26px; }
QPushButton#primary:disabled { background: #b9cff5; border-color: #b9cff5; color: white; }
QPushButton#dropZone { background: transparent; border: none; border-radius: 8px; color: #6a7d9b; padding: 16px; }
QPushButton#dropZone[hasFiles="true"] { padding: 6px 10px; background: #f4f7fc; }
QPushButton#rowButton { padding: 6px 8px; }
QPushButton#segment:checked { background: #e7efff; border-color: #a9c4ff; color: #2463d8; font-weight: 600; }
QListWidget { background: transparent; border: none; outline: none; }
QListWidget::item { background: transparent; border: none; padding: 0; }
QListWidget::item:selected { background: #e8effb; border-radius: 12px; }
QProgressBar { border: none; background: #e7edf7; border-radius: 5px; min-height: 10px; max-height: 10px; text-align: center; }
QProgressBar::chunk { background: #3478f6; border-radius: 5px; }
QScrollArea { border: none; background: transparent; }
'''
