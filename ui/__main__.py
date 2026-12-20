"""Run from the project environment: python -B -m ui."""
import sys
from pdf_enhancer import worker_entry


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] in (worker_entry.DESKTOP, worker_entry.RENDER):
        return worker_entry.main()
    try:
        from PySide6.QtWidgets import QApplication
        from PySide6.QtCore import QThreadPool
        from pdf_enhancer.paths import retention_days
        from ui.sessions import expire_sessions
        from ui.window import MainWindow
    except ModuleNotFoundError as exc:
        if exc.name and exc.name.startswith(('PySide6','shiboken6')):
            print('缺少 GUI 依赖。请按 README 在项目独立环境手动安装 requirements.txt；程序不会自动下载。',file=sys.stderr)
            return 1
        raise
    if sys.platform == 'win32':
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('PDFEnhancer.Desktop')
    app=QApplication(sys.argv)
    app.setApplicationName('PDF Enhancer')
    if sys.platform == 'win32':
        from PySide6.QtGui import QIcon
        from pdf_enhancer import runtime
        icon = 'pdf-enhancer.ico' if runtime.frozen() else 'pdf-enhancer.svg'
        app.setWindowIcon(QIcon(str(runtime.resource_root()/'ui'/icon)))
    QThreadPool.globalInstance().start(lambda: expire_sessions(retention_days()))
    window=MainWindow();window.show()
    return app.exec()


if __name__=='__main__':
    raise SystemExit(main())
