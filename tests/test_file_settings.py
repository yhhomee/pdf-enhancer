"""Editing drafts must never mutate queued parameters before saving."""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from test_gui_controller import qt_app
from ui.queue import QueueItem


def page(tmp_path, **settings):
    from ui.file_settings import FileSettingsPage
    item=QueueItem(tmp_path/'sample.pdf',settings=settings)
    item.inspection={'inspection':{'page_count':3}}
    widget=FileSettingsPage();widget.load(item);widget.show();QTest.qWait(20)
    return widget,item


def test_draft_and_save_are_separate(tmp_path,qt_app):
    w,item=page(tmp_path,pages='1');saved=[];w.saved.connect(lambda item,values:saved.append((item,values)))
    w.pages.setText('2');w.orientation.setChecked(False)
    assert item.settings=={'pages':'1'} and not saved
    w.save_button.click()
    assert saved==[(item,{'pages':'2','output_scope':'selected','ocr_language':'zh-en','correct_orientation':False})]
    assert item.settings=={'pages':'1'}
    w.close()


@pytest.mark.parametrize('expression',['0','4','3-1','1,,2','a'])
def test_invalid_page_draft_stays_open(tmp_path,qt_app,expression):
    w,item=page(tmp_path);saved=[];w.saved.connect(lambda *args:saved.append(args))
    w.pages.setText(expression);w.save_button.click()
    assert not saved and w.error.isVisible() and w.pages.text()==expression
    assert not item.settings
    w.close()


def test_unknown_page_count_validates_without_expanding_ranges(tmp_path,qt_app):
    w,item=page(tmp_path);item.inspection=None;w.load(item);saved=[]
    w.saved.connect(lambda item,values:saved.append(values))
    w.pages.setText('1-999999999999');w.save_button.click()
    assert saved[0]['pages']=='1-999999999999'
    w.close()


def test_history_is_read_only_and_escape_discards_draft(tmp_path,qt_app):
    w,item=page(tmp_path);dismissed=[];w.dismissed.connect(lambda:dismissed.append(True))
    w.pages.setText('2');QTest.keyClick(w.pages,Qt.Key.Key_Escape)
    assert dismissed==[True] and not item.settings
    item.status='ok';w.load(item)
    assert not any(control.isEnabled() for control in (w.pages, w.scope, w.language, w.orientation))
    assert not w.save_button.isVisible() and not w.cancel_button.isVisible()
    w.close()
