"""Run separately with Python + PyQt5/6. Qt is real; the Anki host is a stub."""
import os,sys,types,importlib,tempfile,traceback
from pathlib import Path
from types import SimpleNamespace
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
try:
    from PyQt6 import QtWidgets as W, QtGui as G, QtCore as C, QtTest as T
except ImportError:
    from PyQt5 import QtWidgets as W, QtGui as G, QtCore as C, QtTest as T
Qt=C.Qt
app=W.QApplication([])
root=Path(__file__).resolve().parents[1]
pkg=types.ModuleType('pdf_underline_cards')
pkg.__path__=[str(root)]
sys.modules[pkg.__name__]=pkg
sys.path.insert(0,str(root/'tests'))
from test_core import FakeCollection, core
qt=types.ModuleType('aqt.qt')
sys.modules['aqt']=types.ModuleType('aqt')
sys.modules['aqt.qt']=qt
for lib in (W,G,C):
    for name in dir(lib):
        if name.startswith('Q'):setattr(qt,name,getattr(lib,name))
ui=importlib.import_module('pdf_underline_cards.ui')
td=tempfile.TemporaryDirectory()
tmp=Path(td.name)
main=W.QMainWindow()
main.pm=SimpleNamespace(profileFolder=lambda:str(tmp))
main.col=FakeCollection(tmp)
main.col.decks.all_names_and_ids=lambda:[SimpleNamespace(name="한국사",id=1)]
main.col.decks.current=lambda:dict(id=1)
main.reset=lambda:None
errors=[]
W.QMessageBox.warning=lambda *a:errors.append(a[-1])
def menu_actions(menu):
    for a in menu.actions():
        yield a
        if a.menu():yield from menu_actions(a.menu())
def check():
    app.processEvents()
    if errors:raise AssertionError(errors)
win=ui.ReaderWindow(main)
win.show()
win.activateWindow()
check()
assert win.open_btn.isVisible() and win.pick_btn.isVisible()
assert not win.tape_combo.isVisible()
assert win.tape_combo.count()==11
p=tmp/"sample.pdf"
pdf=G.QPdfWriter(str(p))
painter=G.QPainter(pdf)
painter.drawText(1000,2000,"First page")
pdf.newPage()
painter.drawText(1000,2000,"Second page")
painter.end();del pdf
win.continuous_scroll.setChecked(False)
win.open_path(str(p))
check()
assert win.backend.count==2 and win.view.isVisible()
assert win.view.mode=="pan" and not win.tape_combo.isVisible()
assert not win.top_tools.isVisible() and win.top_slot.height()==10
def hover_top():
    G.QCursor.setPos(win.top_slot.mapToGlobal(win.top_slot.rect().center()))
    T.QTest.qWait(90);check()
    assert win.top_tools.isVisible()
def leave_top():
    G.QCursor.setPos(win.view.viewport().mapToGlobal(win.view.viewport().rect().center()))
    T.QTest.qWait(420);check()
    assert not win.top_tools.isVisible()
def viewport_state():
    return (win.view.viewport().size(),win.view.transform(),win.view.horizontalScrollBar().value(),win.view.verticalScrollBar().value())
win.view.verticalScrollBar().setValue(win.view.verticalScrollBar().maximum()//2)
before=viewport_state()
hover_top()
assert viewport_state()==before
# Keep the overlay visible when the dropdown is open and the mouse is outside.
win.deck.showPopup();check()
G.QCursor.setPos(win.view.viewport().mapToGlobal(win.view.viewport().rect().center()))
T.QTest.qWait(420);check()
assert win.top_tools.isVisible()
win.deck.hidePopup();check()
leave_top();assert viewport_state()==before
# Mode-independent context-menu order: minimize first, card action last.
menu=win.view.build_context_menu()
assert menu.actions()[0].text().startswith("카드 추가")
assert any(a.text().startswith("리더 최소화") for a in menu_actions(menu))
menu.deleteLater()
hover_top()
T.QTest.mouseClick(win.mark_btn,Qt.MouseButton.LeftButton);check()
assert win.view.mode=="underline" and win.tape_combo.isVisible()
menu=win.view.build_context_menu()
assert menu.actions()[0].text().startswith("카드 저장")
assert any(a.text().startswith("리더 최소화") for a in menu_actions(menu))
menu2=win.view.build_context_menu(card_last=True)
assert menu2.actions()[0].text().startswith("카드 저장")
assert [a.objectName() for a in menu2.actions()[1:11]]==[f"pucBookmark{i}" for i in range(1,11)]
menu2.deleteLater()
menu.deleteLater()
leave_top();assert not win.tape_combo.isVisible()
# A mask drag entering the hover band must not open the toolbar.
win.view.start=C.QPointF(10,10)
G.QCursor.setPos(win.top_slot.mapToGlobal(win.top_slot.rect().center()))
T.QTest.qWait(120);check();assert not win.top_tools.isVisible()
win.view.start=None
G.QCursor.setPos(win.view.viewport().mapToGlobal(win.view.viewport().rect().center()))
print("Toolbar hover, popup safety, stable viewport, gesture safety and context menu order verified",flush=True)
def drag(start,end):
    v=win.view
    def point(x,y):return v.mapFromScene(C.QPointF(v.pix.boundingRect().width()*x,v.pix.boundingRect().height()*y))
    T.QTest.mousePress(v.viewport(),Qt.MouseButton.LeftButton,pos=point(*start))
    T.QTest.mouseMove(v.viewport(),point(*end))
    T.QTest.mouseRelease(v.viewport(),Qt.MouseButton.LeftButton,pos=point(*end))
    check()
win.view.fit("page")
win.select_tape("blue")
drag((.1,.21),(.75,.21))
win.select_tape("stripe")
drag((.1,.35),(.7,.35))
win.select_tape("dot")
drag((.1,.48),(.7,.48))
assert [m["tape"] for m in win.marks]==["blue","stripe","dot"]
assert len(win.view.overlays)==8
assert win.view.overlays[0].brush().color().name()=="#86c9fa"
print("Qt real window: palette visible only during editing; drag creates independent colored/patterned masks",flush=True)
if os.environ.get("PUC_TEST_SHOT"):win.grab().save(os.environ["PUC_TEST_SHOT"])
T.QTest.keyClick(win.view,Qt.Key.Key_Backspace)
check();assert [m["tape"] for m in win.marks]==["blue","stripe"]
T.QTest.keyClick(win.view,Qt.Key.Key_Return)
check();assert len(main.col.notes)==1 and win.view.mode=="pan" and not win.tape_combo.isVisible()
assert 'data-puc-tape="blue"' in main.col.notes[0]["Marks"]
assert 'data-puc-tape="stripe"' in main.col.notes[0]["Marks"]
assert len(win.page_saved_masks())==2 and not win.marks
assert len(win.view.overlays)==5
assert win.view.overlays[-1].pen().style()==Qt.PenStyle.DashLine
assert win.view.overlays[-1].pen().color().name()=="#126aa4"
assert win.count_label.text()=="저장 2 · 작성 0"
T.QTest.mouseClick(win.reveal_all_masks,Qt.MouseButton.LeftButton);check()
assert win.reveal_all_masks.isChecked() and len(win.view.overlays)==2
assert all(i.brush().style()==Qt.BrushStyle.NoBrush for i in win.view.overlays)
T.QTest.keyClick(win.view,Qt.Key.Key_V);check()
assert not win.reveal_all_masks.isChecked() and len(win.view.overlays)==5
menu=win.view.build_context_menu()
a=next(a for a in menu_actions(menu) if a.text()=="모든 마스크 공개 (V)")
assert a.isCheckable() and not a.isChecked()
a.trigger();check()
assert win.reveal_all_masks.isChecked() and len(win.view.overlays)==2
menu.deleteLater()
T.QTest.keyClick(win.view,Qt.Key.Key_V,Qt.KeyboardModifier.ControlModifier|Qt.KeyboardModifier.AltModifier);check()
assert not win.reveal_all_masks.isChecked() and len(win.view.overlays)==5
T.QTest.keyClick(win.view,Qt.Key.Key_Return);check()
win.select_tape("black")
drag((.1,.38),(.7,.38))
assert len(win.marks)==1 and len(win.page_saved_masks())==2
assert win.view.overlays[-1].pen().color().name()=="#db342d"
assert win.view.overlays[-1].pen().style()==Qt.PenStyle.SolidLine
T.QTest.mouseClick(win.reveal_all_masks,Qt.MouseButton.LeftButton);check()
assert len(win.view.overlays)==3 and win.reveal_all_masks.isChecked()
T.QTest.keyClick(win.view,Qt.Key.Key_Return);check()
assert win.reveal_all_masks.isChecked() and len(win.view.overlays)==3
assert all(i.pen().style()==Qt.PenStyle.DashLine for i in win.view.overlays)
assert len(main.col.notes)==2 and main.col.media.writes==1
assert 'data-puc-tape="black"' in main.col.notes[1]["Marks"]
assert main.col.notes[1]["Marks"].count('data-puc-role="context"')==2
assert main.col.notes[1]["Marks"].count('data-puc-role="target"')==1
assert len(win.page_saved_masks())==3
T.QTest.keyClick(win.view,Qt.Key.Key_V);check()
T.QTest.keyClick(win.view,Qt.Key.Key_Right);check();assert win.page==1 and not win.view.overlays
T.QTest.keyClick(win.view,Qt.Key.Key_Left);check();assert win.page==0 and len(win.page_saved_masks())==3
win.close();win.release()
win=ui.ReaderWindow(main);win.show();win.activateWindow();check()
win.open_path(str(p));check()
assert len(win.page_saved_masks())==3 and not win.reveal_all_masks.isChecked()
assert all(i.pen().style()==Qt.PenStyle.DashLine for i in win.view.overlays if i.pen().style()!=Qt.PenStyle.NoPen)
print("Saved masks persist, checkbox and shortcuts, distinct outlines, next card carries old masks, separate pages, reopen OK")
win.view.fit("page")
snapshot=[n["Marks"] for n in main.col.notes]
def saved_point(which):
    index,mark=win.page_saved_entries()[which]
    return win.view.scene_rect(mark["rect"]).center()
def click_saved(which):
    pt=win.view.mapFromScene(saved_point(which))
    T.QTest.mouseClick(win.view.viewport(),Qt.MouseButton.LeftButton,pos=pt);check()
# Use actual D shortcut and actual viewport click to delete a completed mask.
T.QTest.keyClick(win.view,Qt.Key.Key_D);check()
assert win.view.mode=="delete" and win.delete_mode_btn.isChecked()
click_saved(0)
assert [m["tape"] for m in win.page_saved_masks()]==["stripe","black"]
T.QTest.keyClick(win.view,Qt.Key.Key_Z,Qt.KeyboardModifier.ControlModifier|Qt.KeyboardModifier.AltModifier);check()
assert [m["tape"] for m in win.page_saved_masks()]==["blue","stripe","black"]
T.QTest.keyClick(win.view,Qt.Key.Key_Escape);check()
assert win.view.mode=="pan" and not win.delete_mode_btn.isChecked()
# Delete from an exact right-click target, including when all masks are revealed.
T.QTest.keyClick(win.view,Qt.Key.Key_V);check()
menu=win.view.build_context_menu(saved_point(1))
a=next(a for a in menu_actions(menu) if a.text()=="이 저장 마스크 삭제")
assert a.isEnabled()
a.trigger();check();menu.deleteLater()
assert [m["tape"] for m in win.page_saved_masks()]==["blue","black"]
assert [n["Marks"] for n in main.col.notes]==snapshot
# A draft survives deleting and exiting deletion mode.
T.QTest.keyClick(win.view,Qt.Key.Key_Return);check()
win.select_tape("pink")
drag((.1,.62),(.7,.62))
T.QTest.keyClick(win.view,Qt.Key.Key_D);check()
assert win.view.mode=="delete" and len(win.marks)==1
click_saved(0);assert len(win.page_saved_masks())==1 and len(win.marks)==1
T.QTest.keyClick(win.view,Qt.Key.Key_D);check()
assert win.view.mode=="underline" and len(win.marks)==1
T.QTest.keyClick(win.view,Qt.Key.Key_Return);check()
assert len(main.col.notes)==3
new=main.col.notes[-1]["Marks"]
assert new.count('data-puc-role="context"')==1 and 'data-puc-tape="black"' in new
assert 'data-puc-tape="blue"' not in new and 'data-puc-tape="stripe"' not in new
assert [n["Marks"] for n in main.col.notes[:2]]==snapshot
# Restore the last deleted mask without deleting the newly saved pink mask.
win.undo_saved_delete();check()
assert [m["tape"] for m in win.page_saved_masks()]==["blue","black","pink"]
# Bulk deletion requires confirmation and supports undo.
saved_question=W.QMessageBox.question
W.QMessageBox.question=lambda *a,**k:W.QMessageBox.StandardButton.No
win.clear_saved_page();check();assert len(win.page_saved_masks())==3
W.QMessageBox.question=lambda *a,**k:W.QMessageBox.StandardButton.Yes
menu=win.view.build_context_menu()
next(a for a in menu_actions(menu) if a.text()=="현재 페이지 저장 마스크 모두 삭제…").trigger()
check();menu.deleteLater();assert not win.page_saved_masks()
win.undo_saved_delete();check();assert len(win.page_saved_masks())==3
W.QMessageBox.question=saved_question
# Persist a removal and confirm a fresh reader uses the reduced page state.
win.delete_saved_mask(1);check()
assert [m["tape"] for m in win.page_saved_masks()]==["blue","pink"]
T.QTest.keyClick(win.view,Qt.Key.Key_Right);check();assert win.page==1 and not win.page_saved_masks()
T.QTest.keyClick(win.view,Qt.Key.Key_Left);check();assert win.page==0 and len(win.page_saved_masks())==2
win.close();win.release()
win=ui.ReaderWindow(main);win.show();win.activateWindow();check()
win.open_path(str(p));check()
assert [m["tape"] for m in win.page_saved_masks()]==["blue","pink"]
assert len(main.col.notes)==3 and [n["Marks"] for n in main.col.notes[:2]]==snapshot
print("Actual Qt: delete mode click, right-click target, confirmed bulk deletion, undo (including after new card), draft preserved, next card excludes removed marks, page isolation, deletion persisted on reopen")
# White must remain borderless in preview, draft and saved states.
win.view.fit("page")
T.QTest.keyClick(win.view,Qt.Key.Key_Return);check()
win.select_tape("white")
drag((.1,.75),(.7,.75))
white=win.marks[-1]
assert white["tape"]=="white"
white_items=[i for i in win.view.overlays if i.zValue()==8]
assert len(white_items)==1 and white_items[0].pen().style()==Qt.PenStyle.NoPen
assert white_items[0].brush().color().name()=="#ffffff"
# Draw a freehand stroke while card creation is in progress.
old_masks=list(win.marks)
T.QTest.keyClick(win.view,Qt.Key.Key_P);check()
assert win.view.mode=="pen" and not win.pen_panel.isHidden() and win.marks==old_masks
hover_top();assert win.pen_panel.isVisible()
leave_top();assert not win.pen_panel.isVisible()
win.view.fit("page")
drag((.1,.84),(.65,.89))
assert len(win.page_ink())==1 and len(win.view.ink_items)==1
assert win.marks==old_masks
T.QTest.keyClick(win.view,Qt.Key.Key_E);check()
assert win.view.mode=="erase"
v=win.view;stroke=win.page_ink()[0]
pt=stroke["points"][0]
T.QTest.mouseClick(v.viewport(),Qt.MouseButton.LeftButton,pos=v.mapFromScene(C.QPointF(pt[0]*v.pix.boundingRect().width(),pt[1]*v.pix.boundingRect().height())))
check();assert not win.page_ink() and win.marks==old_masks
T.QTest.keyClick(win.view,Qt.Key.Key_Z,Qt.KeyboardModifier.ControlModifier);check()
assert len(win.page_ink())==1 and win.marks==old_masks
T.QTest.keyClick(win.view,Qt.Key.Key_Escape);check()
assert win.view.mode=="underline" and win.marks==old_masks
win.select_tape("green");win.view.fit("page")
drag((.15,.65),(.65,.65))
T.QTest.keyClick(win.view,Qt.Key.Key_Return);check()
assert win.view.mode=="pan" and not win.marks and len(main.col.notes)==4
assert 'data-puc-tape="white"' in main.col.notes[-1]["Marks"]
assert '<svg class="puc-ink"' in main.col.notes[-1]["Marks"]
assert len([i for i in win.view.overlays if i.zValue()==8])==1
T.QTest.keyClick(win.view,Qt.Key.Key_V);check()
assert not any(i.zValue()==8 for i in win.view.overlays)
T.QTest.keyClick(win.view,Qt.Key.Key_V);check()
assert len([i for i in win.view.overlays if i.zValue()==8])==1
# Page ink is independent, kept on new page cards and on reopening.
T.QTest.keyClick(win.view,Qt.Key.Key_Right);check()
assert win.page==1 and not win.page_ink() and not win.view.ink_items
T.QTest.keyClick(win.view,Qt.Key.Key_Left);check()
assert win.page==0 and len(win.page_ink())==1 and len(win.view.ink_items)==1
win.close();win.release()
win=ui.ReaderWindow(main);win.show();win.activateWindow();check()
win.open_path(str(p));check()
assert len(win.page_ink())==1 and len(win.view.ink_items)==1
assert any(m["tape"]=="white" for m in win.page_saved_masks())
# New card keeps white context/ink, existing saved masks unchanged.
T.QTest.keyClick(win.view,Qt.Key.Key_Return);check();win.select_tape("yellow");win.view.fit("page")
drag((.1,.93),(.7,.93))
T.QTest.keyClick(win.view,Qt.Key.Key_Return);check()
assert 'data-puc-tape="white" data-puc-role="context"' in main.col.notes[-1]["Marks"]
assert '<svg class="puc-ink"' in main.col.notes[-1]["Marks"] and main.col.media.writes==1
# White can be explicitly deleted in reader; no outline needed.
white_index=next(i for i,m in enumerate(win.page_saved_masks()) if m["tape"]=="white")
menu=win.view.build_context_menu(win.view.scene_rect(win.page_saved_masks()[white_index]["rect"]).center())
action=next(a for a in menu_actions(menu) if a.text()=="이 저장 마스크 삭제")
assert action.isEnabled();action.trigger();check();menu.deleteLater()
assert not any(m["tape"]=="white" for m in win.page_saved_masks())
assert len(win.page_ink())==1
# Qt's Control+M is the platform shortcut; on macOS Qt maps it to Command+M.
T.QTest.keyClick(win.view,Qt.Key.Key_M,Qt.KeyboardModifier.ControlModifier);check()
assert win.isMinimized()
win.showNormal();win.activateWindow();check()
assert not win.isMinimized()
win.toggle_full();check();assert win.isFullScreen()
win.minimize_reader();check();assert win.isMinimized() and not win.isFullScreen()
win.showNormal();check();assert len(win.page_ink())==1
print("Qt: white mask preview/draft/saved/reveal/delete; pen/eraser/undo independent of mask draft; pen page isolation/persistence, saved-card overlay and media reuse; Ctrl+M minimize normal and fullscreen")
# Continuous mode: multiple page frames in one scene and bounded lazy raster cache.
win.continuous_scroll.setChecked(True);check()
assert win.view.continuous and len(win.view.frames)==2
v=win.view
assert v.frames[1].sceneBoundingRect().top()>v.frames[0].sceneBoundingRect().bottom()
v.fit("page");v.zoom(.56);T.QTest.qWait(350);check()
vr=v.mapToScene(v.viewport().rect()).boundingRect()
assert vr.intersects(v.frames[0].sceneBoundingRect()) and vr.intersects(v.frames[1].sceneBoundingRect())
# Check actual visible page images, then click page two at a point while page one
# is still present and create the card on the clicked page.
T.QTest.qWait(650);check()
assert 0 in v.pictures and 1 in v.pictures
second=v.frames[1].sceneBoundingRect()
target=C.QPointF(second.center().x(),second.top()+second.height()*.2)
menu=v.build_context_menu(target)
assert win.page==1
assert menu.actions()[0].text().startswith("카드 추가")
menu.actions()[0].trigger();check();menu.deleteLater()
assert v.mode=="underline"
# Same geometry regardless of page offset; click and drag in document coordinates.
v.fit("page");check()
def active_point(x,y):
    b=v.pix.boundingRect()
    return v.mapFromScene(v.pix.mapToScene(C.QPointF(b.width()*x,b.height()*y)))
def active_drag(a,b):
    T.QTest.mousePress(v.viewport(),Qt.MouseButton.LeftButton,pos=active_point(*a))
    T.QTest.mouseMove(v.viewport(),active_point(*b))
    T.QTest.mouseRelease(v.viewport(),Qt.MouseButton.LeftButton,pos=active_point(*b))
    check()
win.select_tape("blue");active_drag((.13,.36),(.63,.40))
assert len(win.marks)==1 and win.marks[0]["rect"][0]>.1 and win.marks[0]["rect"][0]<.16
old=list(win.marks)
# Scroll while drafting, then select another page: keep the previous page masks.
v.scroll_to_page(0);T.QTest.qWait(180);check()
assert win.draft_marks(1)==old
assert v.select_at(v.frames[0].sceneBoundingRect().center(),notify=False)
assert win.page==0 and win.draft_marks(1)==old and not win.marks
v.scroll_to_page(1);assert v.select_at(v.frames[1].sceneBoundingRect().center(),notify=False);check()
assert win.marks==old
# Reader-only cover in pen tool. It must not alter the card marks.
T.QTest.keyClick(v,Qt.Key.Key_W);check()
assert v.mode=="cover"
active_drag((.12,.49),(.62,.57))
assert len(win.reader_covers["1"])==1 and len(v.cover_items)==1 and win.marks==old
T.QTest.mouseClick(v.viewport(),Qt.MouseButton.LeftButton,pos=active_point(.3,.53));check()
assert win.reader_covers["1"][0]["revealed"] and not v.cover_items
T.QTest.mouseClick(v.viewport(),Qt.MouseButton.LeftButton,pos=active_point(.3,.53));check()
assert not win.reader_covers["1"][0]["revealed"] and len(v.cover_items)==1
T.QTest.keyClick(v,Qt.Key.Key_W,Qt.KeyboardModifier.ShiftModifier);check()
assert win.covers_revealed and not v.cover_items
T.QTest.keyClick(v,Qt.Key.Key_W,Qt.KeyboardModifier.ShiftModifier);check()
assert not win.covers_revealed and len(v.cover_items)==1
T.QTest.keyClick(v,Qt.Key.Key_Escape);check()
assert v.mode=="underline" and win.marks==old
T.QTest.keyClick(v,Qt.Key.Key_Return);check()
assert v.mode=="pan" and not win.marks
note=main.col.notes[-1]
assert "p. 2" in note["Source"] and note["Marks"].count("puc-mark")==1 and 'data-puc-tape="blue"' in note["Marks"] and 'data-puc-tape="white"' not in note["Marks"]
assert win.image_page==1 and max(win.original.width(),win.original.height())>=4799
# No text-only mode: read directly from a normal mouse selection, in the
# same default state used by bookmark masking. Extraction is lazy on Copy.
assert v.mode=="pan"
v.fit("page");check()
calls=[];extract=win.extract_region_text
win.extract_region_text=lambda r:(calls.append(list(r)),extract(r))[1]
active_drag((.025,.025),(.95,.95))
assert v.mode=="pan" and win.has_text_selection() and not calls
selected=v.selection
menu=v.build_context_menu(v.scene_rect(selected[1]).center())
copy_action=next(a for a in menu.actions() if a.text().startswith("선택한 글자 복사"))
assert copy_action.isEnabled()
T.QTest.keyClick(v,Qt.Key.Key_C,Qt.KeyboardModifier.ControlModifier);check()
assert "Second page" in app.clipboard().text(),repr(app.clipboard().text())
assert len(calls)==1 and v.selection==selected and v.mode=="pan"
# The same selection is available by context click and physical Command alias.
app.clipboard().setText("sentinel")
copy_action.trigger();check()
assert "Second page" in app.clipboard().text() and len(calls)==1
app.clipboard().setText("sentinel")
T.QTest.keyClick(v,Qt.Key.Key_C,Qt.KeyboardModifier.MetaModifier);check()
assert "Second page" in app.clipboard().text()
menu.deleteLater()
# Clear selection and confirm old text cannot be copied again.
T.QTest.keyClick(v,Qt.Key.Key_Escape);check()
assert not win.has_text_selection() and not win.selected_text
app.clipboard().setText("sentinel")
T.QTest.keyClick(v,Qt.Key.Key_C,Qt.KeyboardModifier.ControlModifier);check()
assert app.clipboard().text()=="sentinel"
# Horizontal single-line drag still creates a usable rectangle.
active_drag((.1,.20),(.55,.20))
assert win.has_text_selection() and v.selection[1][3]>0
T.QTest.keyClick(v,Qt.Key.Key_Escape);check()
# Existing text-mode shortcut simply returns to ordinary reading mode.
T.QTest.keyClick(v,Qt.Key.Key_T);check()
assert v.mode=="pan"
win.extract_region_text=extract
print("Default reading mode mouse selection + Cmd/Ctrl+C and context Copy, lazy extraction, stale-selection clearing, horizontal drag verified",flush=True)
# Actual Ctrl/Cmd wheel events and continuous native gesture handler.
before=v.transform().m11()
pos=C.QPointF(v.viewport().rect().center())
wheel=G.QWheelEvent(pos,C.QPointF(v.viewport().mapToGlobal(pos.toPoint())),C.QPoint(0,0),C.QPoint(0,120),Qt.MouseButton.NoButton,Qt.KeyboardModifier.ControlModifier,Qt.ScrollPhase.NoScrollPhase,False)
app.sendEvent(v.viewport(),wheel);check()
assert v.transform().m11()>before
wheel2=G.QWheelEvent(pos,C.QPointF(v.viewport().mapToGlobal(pos.toPoint())),C.QPoint(0,0),C.QPoint(0,-120),Qt.MouseButton.NoButton,Qt.KeyboardModifier.MetaModifier,Qt.ScrollPhase.NoScrollPhase,False)
app.sendEvent(v.viewport(),wheel2);check()
assert abs(v.transform().m11()-before)<1e-6
class NativeZoom:
    def type(self):return C.QEvent.Type.NativeGesture
    def gestureType(self):return Qt.NativeGestureType.ZoomNativeGesture
    def value(self):return .1
    def localPos(self):return pos
    def accept(self):pass
assert v.handle_gesture(NativeZoom()) and v.transform().m11()>before
# Toggle continuous off and on without corrupting current page or reader covers.
win.continuous_scroll.setChecked(False);check()
assert not v.continuous and win.page==1 and len(win.reader_covers["1"])==1
win.continuous_scroll.setChecked(True);check()
assert v.continuous and win.page==1
# Scrollbar selects page in pan, maintaining continuous geometry.
v.scroll_to_page(0);check()
v.verticalScrollBar().setValue(v.verticalScrollBar().minimum()+1)
T.QTest.qWait(250);check()
assert win.page==0
# Persist mode and cover independently when reopening.
win.close();win.release()
win=ui.ReaderWindow(main);win.show();win.activateWindow();check()
assert win.continuous_scroll.isChecked()
win.open_path(str(p));check()
assert win.view.continuous and len(win.reader_covers["1"])==1
print("Continuous: two visible pages, lazy rendering, context click targets page 2, draft retained across page selection, full-resolution media; reader-only covers open/reclose/independent; text+clipboard; modifier wheel+native pinch handler; mode and covers persist",flush=True)
# Real QMenu positioning: align the dynamic card action next to the cursor.
screen=app.primaryScreen().availableGeometry()
for y in (screen.top()+30,screen.center().y(),screen.bottom()-35):
    cursor=C.QPoint(screen.center().x(),y)
    menu,card,anchor=win.view.anchored_context_menu(win.view.pix.sceneBoundingRect().center(),cursor)
    positions=[]
    def measure():
        rect=menu.actionGeometry(card)
        center=menu.mapToGlobal(rect.center())
        positions.append((abs(center.y()-cursor.y()),rect.height()))
        menu.close()
    C.QTimer.singleShot(60,measure)
    menu.exec(anchor,card)
    assert positions and menu.actions()[0] is card,positions
    menu.deleteLater()
print("Real popup retains fixed card-first/bookmark order at top, middle and bottom screen positions",flush=True)
# Region-first workflow: exact selected rectangle, bookmark settings and click toggling.
v=win.view
win.selection_mode();v.fit("page");check()
win.reveal_all_masks.setChecked(False)
win.bookmarks[0]="cover";win.bookmarks[1]="mask:white"
def selected_drag(a,b):
    T.QTest.mousePress(v.viewport(),Qt.MouseButton.LeftButton,pos=active_point(*a))
    T.QTest.mouseMove(v.viewport(),active_point(*b))
    T.QTest.mouseRelease(v.viewport(),Qt.MouseButton.LeftButton,pos=active_point(*b))
    check();assert v.selection is not None
    return list(v.selection[1])
initial_marks=len(win.marks);initial_covers=len(win.reader_covers.get(str(win.page),[]))
rect=selected_drag((.12,.12),(.42,.19))
menu=v.build_context_menu(v.scene_rect(rect).center())
assert menu.actions()[0].objectName()=="pucCardAction"
assert [a.objectName() for a in menu.actions()[1:11]]==[f"pucBookmark{i}" for i in range(1,11)]
menu.actions()[1].trigger();check()
assert len(win.reader_covers[str(win.page)])==initial_covers+1 and len(win.marks)==initial_marks
assert win.reader_covers[str(win.page)][-1]["rect"]==rect
point=v.mapFromScene(v.scene_rect(rect).center())
T.QTest.mouseClick(v.viewport(),Qt.MouseButton.LeftButton,pos=point);check()
assert win.reader_covers[str(win.page)][-1]["revealed"]
T.QTest.mouseClick(v.viewport(),Qt.MouseButton.LeftButton,pos=point);check()
assert not win.reader_covers[str(win.page)][-1]["revealed"]
rect2=selected_drag((.15,.27),(.44,.35))
menu=v.build_context_menu(v.scene_rect(rect2).center())
menu.actions()[2].trigger();check()
assert len(win.marks)==initial_marks+1 and win.marks[-1]["rect"]==rect2 and win.marks[-1]["tape"]=="white"
key=v.mask_key(win.marks[-1],False,win.page)
point=v.mapFromScene(v.scene_rect(rect2).center())
T.QTest.mouseClick(v.viewport(),Qt.MouseButton.LeftButton,pos=point);check()
assert key in win.mask_click_overrides
T.QTest.mouseClick(v.viewport(),Qt.MouseButton.LeftButton,pos=point);check()
assert key not in win.mask_click_overrides
menu=v.build_context_menu()
assert menu.actions()[0].text().startswith("카드 저장")
menu.actions()[0].trigger();check()
assert main.col.notes[-1]["Marks"].count('data-puc-role="target"')==1
assert 'data-puc-tape="white" data-puc-role="target"' in main.col.notes[-1]["Marks"]
# Confirm cover's exact position is absent from stored mask data.
assert core.mark_html([core.make_mark(rect,"white")]) not in main.col.notes[-1]["Marks"]
win.persist();win.close();win.release()
win=ui.ReaderWindow(main);win.show();win.activateWindow();check();win.open_path(str(p));check()
assert win.bookmarks[:2]==["cover","mask:white"]
print("Exact drag then bookmark: cover excluded from card; white mask included; click opens/recloses; configured slots persisted",flush=True)
# Hand tool is assignable, without overwriting existing bookmarks.
v=win.view
win.bookmarks[2]="hand"
menu=v.build_context_menu()
assert menu.actions()[3].text().startswith("3. 손바닥")
menu.actions()[3].trigger();check();menu.deleteLater()
assert v.mode=="hand" and v.cursor().shape()==Qt.CursorShape.OpenHandCursor
assert win.bookmarks[:2]==["cover","mask:white"]
# Opening a mask/cover by single click still works in hand mode.
v.fit("page");check()
covers=win.page_cover_entries()
assert covers
index,cover=covers[-1]
point=v.mapFromScene(v.scene_rect(cover["rect"]).center())
before_reveal=bool(cover.get("revealed"))
T.QTest.mouseClick(v.viewport(),Qt.MouseButton.LeftButton,pos=point);check()
assert win.reader_covers[str(win.page)][index]["revealed"]!=before_reveal
T.QTest.mouseClick(v.viewport(),Qt.MouseButton.LeftButton,pos=point);check()
assert win.reader_covers[str(win.page)][index]["revealed"]==before_reveal
import copy
saved_before=copy.deepcopy(win.saved_masks);covers_before=copy.deepcopy(win.reader_covers)
# At high zoom, verify a real left-button drag moves both axes by exactly
# the mouse delta, including a reverse drag; no new annotation or selection.
def verify_hand_drag():
    v.fit("width");v.zoom(2.5);check()
    h=v.horizontalScrollBar(); vertical=v.verticalScrollBar()
    h.setValue(h.minimum()+max(0,(h.maximum()-h.minimum())//2))
    vertical.setValue(vertical.minimum()+max(0,(vertical.maximum()-vertical.minimum())//2))
    check()
    assert h.maximum()-h.minimum()>100 and vertical.maximum()-vertical.minimum()>100
    start=v.viewport().rect().center()
    end=start+C.QPoint(43,57)
    hv=(h.value(),vertical.value())
    T.QTest.mousePress(v.viewport(),Qt.MouseButton.LeftButton,pos=start);check()
    assert v.cursor().shape()==Qt.CursorShape.ClosedHandCursor
    T.QTest.mouseMove(v.viewport(),end)
    T.QTest.mouseRelease(v.viewport(),Qt.MouseButton.LeftButton,pos=end);check()
    assert (h.value(),vertical.value())==(hv[0]-43,hv[1]-57),(hv,h.value(),vertical.value())
    assert v.hand_drag is None and v.cursor().shape()==Qt.CursorShape.OpenHandCursor
    T.QTest.mousePress(v.viewport(),Qt.MouseButton.LeftButton,pos=end)
    T.QTest.mouseMove(v.viewport(),start)
    T.QTest.mouseRelease(v.viewport(),Qt.MouseButton.LeftButton,pos=start);check()
    assert (h.value(),vertical.value())==hv
    assert v.selection is None and not win.marks
    assert win.saved_masks==saved_before and win.reader_covers==covers_before
verify_hand_drag()
win.continuous_scroll.setChecked(False);check()
assert not v.continuous
win.hand_mode();verify_hand_drag()
T.QTest.keyClick(v,Qt.Key.Key_R);check();assert v.mode=="pan"
T.QTest.keyClick(v,Qt.Key.Key_H);check();assert v.mode=="hand"
# Esc leaves the hand tool without cancelling the card being created.
win.marks.append(core.make_mark([.1,.2,.1,.03],"yellow"))
draft=copy.deepcopy(win.marks)
T.QTest.keyClick(v,Qt.Key.Key_Escape);check()
assert v.mode=="pan" and win.marks==draft
win.reset_draft();win.update_controls()
win.persist();win.close();win.release()
win=ui.ReaderWindow(main);win.show();win.activateWindow();check();win.open_path(str(p));check()
assert win.bookmarks[:3]==["cover","mask:white","hand"]
print("Hand bookmark: left drag exact two-axis movement in continuous and single-page views, click toggle, mode switching, draft preservation and persistence verified",flush=True)
# Only default reading mode needed, including a single-page view; old text
# bookmark is converted to the copy action and slot positions are preserved.
assert not win.view.continuous
v=win.view;v.fit("page");check()
active_drag((.025,.025),(.95,.95));check()
assert v.mode=="pan" and win.has_text_selection()
T.QTest.keyClick(v,Qt.Key.Key_C,Qt.KeyboardModifier.ControlModifier);check()
assert ("First page" if win.page==0 else "Second page") in app.clipboard().text()
win.view.clear_selection()
win.state["bookmarks"][8]="text"
core.save_state(win.state_path,win.state)
# Close normally first (persist current state), then simulate an older profile.
win.close();win.release()
st=core.load_state(win.state_path);st["bookmarks"][8]="text";core.save_state(win.state_path,st)
win=ui.ReaderWindow(main);win.show();win.activateWindow();check();win.open_path(str(p));check()
assert win.bookmarks[8]=="copy" and win.bookmarks[:3]==["cover","mask:white","hand"]
print("Single-page default text copy and legacy text bookmark migration verified",flush=True)
# Unified chronological undo: actions across all editing modes, no action
# recorded just for changing tools. Use actual reader keys and bookmark action.
v=win.view;v.fit("page");check()
assert not win.undo_history
initial_masks=copy.deepcopy(win.page_saved_masks())
initial_ink=copy.deepcopy(win.page_ink())
initial_cover=copy.deepcopy(win.reader_covers.get(str(win.page),[]))
initial_visibility=win.reveal_all_masks.isChecked()
win.selection_mode()
active_drag((.11,.12),(.35,.17));win.apply_bookmark("mask:yellow");check()
first=copy.deepcopy(win.marks);assert len(first)==1
win.toggle_pen_mode();active_drag((.55,.40),(.75,.46));check()
second=copy.deepcopy(win.page_ink());assert len(second)==len(initial_ink)+1
win.toggle_cover_mode();active_drag((.55,.60),(.77,.65));check()
third=copy.deepcopy(win.reader_covers[str(win.page)]);assert len(third)==len(initial_cover)+1
win.toggle_reveal();check()
assert len(win.undo_history)==4 and win.reveal_all_masks.isChecked()!=initial_visibility
win.hand_mode();check()
assert len(win.undo_history)==4
T.QTest.keyClick(v,Qt.Key.Key_Z,Qt.KeyboardModifier.ControlModifier);check()
assert len(win.undo_history)==3 and win.reveal_all_masks.isChecked()==initial_visibility
assert win.marks==first and win.page_ink()==second and win.reader_covers[str(win.page)]==third
# The existing "현재 작업 되돌리기" bookmark and keyboard shortcut share the same stack.
win.bookmarks[9]="undo"
menu=v.build_context_menu();menu.actions()[10].trigger();check();menu.deleteLater()
assert len(win.undo_history)==2 and win.reader_covers[str(win.page)]==initial_cover
T.QTest.keyClick(v,Qt.Key.Key_Backspace);check()
assert len(win.undo_history)==1 and win.page_ink()==initial_ink and win.marks==first
win.undo_current_tool();check()
assert not win.undo_history and not win.marks and win.page_saved_masks()==initial_masks
assert v.mode=="hand" # mode did not dictate which operation was undone.
# Deletion and creation can be undone in the same chain. Anki note objects
# are unchanged; the explicit saved-mask restoration doesn't double-undo.
if win.page_saved_masks():
    note_count=len(main.col.notes);win.delete_saved_mask(0);check()
    win.selection_mode();active_drag((.15,.22),(.34,.27));win.apply_bookmark("cover");check()
    assert len(win.undo_history)==2
    win.undo_current_tool();check();assert len(win.undo_history)==1
    win.undo_current_tool();check()
    assert not win.undo_history and win.page_saved_masks()==initial_masks and len(main.col.notes)==note_count
# Multiple erased strokes during one held gesture are a single undo record.
win.toggle_pen_mode()
active_drag((.10,.74),(.18,.74));active_drag((.32,.76),(.40,.76));check()
previous_ink=copy.deepcopy(win.page_ink())
v.erasing=True;v.erase_recorded=False
win.erase_ink(len(win.page_ink())-1);win.erase_ink(len(win.page_ink())-1)
v.erasing=False;v.erase_recorded=False
assert len(win.undo_history)==3 and len(win.page_ink())==len(previous_ink)-2
win.hand_mode();win.undo_current_tool();check();assert win.page_ink()==previous_ink and len(win.undo_history)==2
win.undo_current_tool();win.undo_current_tool();check();assert win.page_ink()==initial_ink and not win.undo_history
# Whole-draft clear and cancel are undoable in the same sequence.
win.selection_mode();active_drag((.11,.12),(.35,.17));win.apply_bookmark("mask:blue");check()
first=copy.deepcopy(win.marks)
win.clear_marks();check();assert not win.marks
win.undo_current_tool();check();assert win.marks==first
win.undo_current_tool();check();assert not win.marks and not win.undo_history
# Cross-page deletion remains the most recent edit; navigation does not
# pollute the history, and undo repairs the original page's saved masks.
if win.page_saved_masks():
    old_page=win.page;saved_state=copy.deepcopy(win.saved_masks)
    win.delete_saved_mask(0);check();win.change_page(1-old_page);check()
    win.undo_current_tool();check()
    assert win.saved_masks==saved_state and not win.undo_history
print("Unified undo: mask → pen → cover → reveal reversed from hand mode through bookmark/keys; deletion, eraser gesture, clear, cross-page chronology verified",flush=True)
# Deck list refresh when the dropdown is opened, with reader kept alive.
# Simulate modern backend bulk filtering and the legacy API separately.
deck_rows={1:{"name":"한국사","dyn":0}}
requests=[]
def list_decks(*,skip_empty_default,include_filtered):
    requests.append((skip_empty_default,include_filtered))
    return [SimpleNamespace(name=d["name"],id=i) for i,d in deck_rows.items() if include_filtered or not d["dyn"]]
main.col.decks.all_names_and_ids=list_decks
main.col.decks.get=lambda i,default=True:deck_rows.get(i)
win.refresh_decks();check();assert win.deck.currentData()==1
deck_rows[2]={"name":"한국사::신규 빈 덱","dyn":0}
deck_rows[3]={"name":"임시 필터 덱","dyn":1}
assert win.deck.findData(2)==-1
# Real popup invocation performs latest read without rebuilding the PDF.
win.deck.showPopup();check()
assert requests[-1]==(False,False) and win.deck.findData(2)>=0 and win.deck.findData(3)==-1
assert win.deck.currentData()==1
win.deck.hidePopup();check()
# Select new deck and retain ID after rename while draft is present.
win.deck.setCurrentIndex(win.deck.findData(2));win.selection_mode();v=win.view;v.fit("page");check()
active_drag((.13,.12),(.35,.17));win.apply_bookmark("mask:yellow");check()
draft=copy.deepcopy(win.marks)
deck_rows[2]["name"]="한국사::새로운 이름"
win.deck.showPopup();check()
assert win.deck.currentData()==2 and win.deck.currentText()=="한국사::새로운 이름" and win.marks==draft
win.deck.hidePopup();check()
# Delete target while reader stays open. Save must not fall back to default.
del deck_rows[2]
num_notes=len(main.col.notes)
win.save_card();check()
assert win.deck.currentIndex()==-1 and not win.save_btn.isEnabled()
assert len(main.col.notes)==num_notes and win.marks==draft
win.deck.showPopup();check();assert win.deck.currentData() is None
win.deck.hidePopup();check()
# Compatibility path for old Anki builds.
deck_rows[4]={"name":"한국사::새 덱","dyn":0}
main.col.decks.all_names_and_ids=lambda:[SimpleNamespace(name=d["name"],id=i) for i,d in deck_rows.items()]
win.deck.showPopup();check();assert win.deck.findData(4)>=0 and win.deck.findData(3)==-1
win.deck.hidePopup();check()
win.deck.setCurrentIndex(win.deck.findData(4))
# Read failure keeps previous choices and draft, and never attempts a save.
def deck_error():raise RuntimeError("simulated temporary collection error")
main.col.decks.all_names_and_ids=deck_error
assert not win.refresh_decks()
assert win.deck.currentData()==4 and win.marks==draft
win.save_card();check();assert len(main.col.notes)==num_notes
main.col.decks.all_names_and_ids=list_decks
calls=[];add_note=main.col.add_note
main.col.add_note=lambda note,did:(calls.append(did),add_note(note,did))[1]
win.save_card();check()
assert calls==[4] and len(main.col.notes)==num_notes+1 and not win.marks
# Showing the already-existing reader also refreshes choices.
win.hide();check()
deck_rows[5]={"name":"다시 열 때 나타나는 덱","dyn":0}
win.show();win.activateWindow();check()
assert win.deck.findData(5)>=0 and win.deck.currentData()==4
print("Live deck popup/show/save refresh verified: new empty and nested deck, rename, removed target blocked, filtered excluded, old API and error recovery, correct saved deck ID",flush=True)
# Check every advertised keyboard binding through genuine Qt KeyPress events
# while reader's checkbox, rather than PDF canvas, receives focus.
from pdf_underline_cards import shortcuts as sk
from pdf_underline_cards import core
keys=[]
original={}
for _,method,_ in sk.READER_BINDINGS:
    if method.startswith("bookmark_"):continue
    if method not in original:
        original[method]=getattr(win,method)
        setattr(win,method,lambda m=method:keys.append(m))
original["run_bookmark_slot"]=win.run_bookmark_slot
win.run_bookmark_slot=lambda i:keys.append(f"bookmark_{i}")
win.reveal_all_masks.setFocus()
for seq,method,label in sk.READER_BINDINGS:
    combo=sk.combined(seq); key=combo & ~(sk.SHIFT|sk.CTRL|sk.ALT|sk.META)
    mods=combo & (sk.SHIFT|sk.CTRL|sk.ALT|sk.META)
    keys.clear()
    event=G.QKeyEvent(C.QEvent.Type.KeyPress,key,Qt.KeyboardModifier(mods))
    app.sendEvent(win.reveal_all_masks,event);check()
    assert keys==[method],(seq,method,keys)
# Conflicting Qt shortcut is bypassed; Meta alias works too.
conflict=qt.QShortcut(G.QKeySequence("V"),win);conflict.activated.connect(lambda:keys.append("conflict"))
keys.clear();T.QTest.keyClick(win.reveal_all_masks,Qt.Key.Key_V);check();assert keys==["toggle_reveal"],keys
keys.clear();T.QTest.keyClick(win.reveal_all_masks,Qt.Key.Key_M,Qt.KeyboardModifier.MetaModifier);check();assert keys==["minimize_reader"],keys
# Native editing keys are not consumed.
win.prompt.setText("abc");keys.clear();T.QTest.keyClick(win.prompt,Qt.Key.Key_V);check();assert not keys
for method,fn in original.items():setattr(win,method,fn)
print("All reader key bindings, other-widget focus, Qt shortcut collision, Meta alias, and text-edit isolation verified",flush=True)
# Native review filter routes the four PDF-specific shortcuts only.
win.close();win.release()
main.state="review"
main.reviewer=SimpleNamespace(card=SimpleNamespace(note_type=lambda:{"name":core.MODEL}),web=SimpleNamespace(eval=lambda script:keys.append(script)))
native=sk.ReviewerKeys(main);main.show();main.activateWindow();check()
for k in "JKLH":
    keys.clear();T.QTest.keyClick(main,getattr(Qt.Key,"Key_"+k),Qt.KeyboardModifier.ShiftModifier);check()
    assert len(keys)==1 and 'Key'+k in keys[0]
main.reviewer.card=SimpleNamespace(note_type=lambda:{"name":"Other"})
keys.clear();T.QTest.keyClick(main,Qt.Key.Key_J,Qt.KeyboardModifier.ShiftModifier);check();assert not keys
app.removeEventFilter(native)
print("Native reviewer routes Shift+J/K/L/H only for PDF card type",flush=True)
td.cleanup()

