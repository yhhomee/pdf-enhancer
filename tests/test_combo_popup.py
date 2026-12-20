"""Hovered dropdown text must remain visibly readable in the rendered popup."""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from test_gui_controller import qt_app


@pytest.mark.parametrize('field',['scope','language'])
def test_popup_hover_renders_dark_text_and_selection_works(tmp_path,qt_app,field):
    from ui.file_settings import FileSettingsPage
    from ui.queue import QueueItem
    from ui.theme import STYLE
    card=FileSettingsPage();card.load(QueueItem(tmp_path/'test4.pdf'));card.setStyleSheet(STYLE)
    card.resize(650,330);card.show();QTest.qWait(30)
    combo=getattr(card,field)
    try:
        combo.showPopup();QTest.qWait(30)
        view=combo.view();index=combo.model().index(0,0);rect=view.visualRect(index)
        view.setCurrentIndex(index);QTest.mouseMove(view.viewport(),rect.center());QTest.qWait(30)
        image=view.viewport().grab().toImage()
        image.save(str(tmp_path/(field+'-hover.png')))
        # Exclude the frame/checkmark: glyphs in the label must contrast with the pale row.
        colors=[image.pixelColor(x,y) for y in range(rect.top()+3,rect.bottom()-2)
                for x in range(rect.left()+24,min(rect.left()+220,image.width()-3))]
        assert sum(c.alpha()>200 and c.lightness()<150 for c in colors)>20
        target=combo.model().index(1 if field=='scope' else 0,0)
        QTest.mouseClick(view.viewport(),Qt.MouseButton.LeftButton,pos=view.visualRect(target).center())
        assert combo.currentData()==('complete' if field=='scope' else 'zh-en')
    finally:
        combo.hidePopup();card.close()
