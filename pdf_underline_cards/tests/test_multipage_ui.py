"""Real Qt widgets and PDF backend, fake Anki collection; test page crossing,
actual saved image and coordinate geometry, page-local state/undo, single-page output."""
import os,sys,types,tempfile
from pathlib import Path
from types import SimpleNamespace
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
try:from PyQt6 import QtWidgets as W,QtGui as G,QtCore as C,QtTest as T
except ImportError:from PyQt5 import QtWidgets as W,QtGui as G,QtCore as C,QtTest as T
app=W.QApplication([])
root=Path(__file__).resolve().parents[1]
pkg=types.ModuleType("pdf_underline_cards");pkg.__path__=[str(root)];sys.modules[pkg.__name__]=pkg
qt=types.ModuleType("aqt.qt");sys.modules["aqt"]=types.ModuleType("aqt");sys.modules["aqt.qt"]=qt
for lib in (W,G,C):
    for name in dir(lib):
        if name.startswith("Q"):setattr(qt,name,getattr(lib,name))
from test_excerpt import Collection
from pdf_underline_cards import ui,core
from pdf_underline_cards.excerpt_core import CardMarkup
from pdf_underline_cards.multipage import stack_layout,project_mark,project_stroke,compose_pages,page_label
td=tempfile.TemporaryDirectory();temp=Path(td.name)
main=W.QMainWindow();main.pm=SimpleNamespace(profileFolder=lambda:str(temp));main.col=Collection(temp)
main.col.decks.all_names_and_ids=lambda:[SimpleNamespace(name="여러 페이지",id=1)]
main.col.decks.current=lambda:dict(id=1);main.reset=lambda:None
warnings=[];W.QMessageBox.warning=lambda *a:warnings.append(a[-1])
W.QMessageBox.question=lambda *a: W.QMessageBox.StandardButton.Yes
source=temp/"two_pages.pdf"
writer=G.QPdfWriter(str(source));painter=G.QPainter(writer)
painter.fillRect(C.QRect(0,0,5000,5000),G.QColor("#eeeeff"));painter.drawText(500,1000,"page one");writer.newPage()
painter.fillRect(C.QRect(0,0,5000,5000),G.QColor("#ffeeee"));painter.drawText(500,1000,"page two")
painter.end();del writer
win=ui.ReaderWindow(main);win.show();app.processEvents()
win.continuous_scroll.setChecked(True);win.open_path(str(source));app.processEvents()
v=win.view
def check():
    app.processEvents()
    assert not warnings,warnings
def at(page,x,y):
    f=v.frames[page];r=f.boundingRect()
    return v.mapFromScene(f.mapToScene(C.QPointF(x*r.width(),y*r.height())))
def drag(a,b):
    T.QTest.mousePress(v.viewport(),C.Qt.MouseButton.LeftButton,pos=a)
    T.QTest.mouseMove(v.viewport(),b)
    T.QTest.mouseRelease(v.viewport(),C.Qt.MouseButton.LeftButton,pos=b)
    check()
win.start_underline();win.select_tape("white")
v.fit("page");check();v.scroll_to_page(0);check()
drag(at(0,.12,.3),at(0,.42,.36))
assert win.page==0 and win.draft_count()==1
a=win.draft_marks(0)[0]
v.scroll_to_page(1);check()
win.select_tape("blue")
drag(at(1,.2,.3),at(1,.55,.38))
assert win.page==1 and win.draft_page_ids()==[0,1] and win.draft_marks(0)==[a]
assert win.save_btn.isEnabled()
# Undo last page, retain the first; then draw again and test grouped boundary drag.
win.undo_current_tool();check();assert win.draft_page_ids()==[0]
v.scroll_to_page(1);check()
drag(at(1,.2,.3),at(1,.55,.38))
assert win.draft_page_ids()==[0,1]
f0=v.frames[0].sceneBoundingRect();f1=v.frames[1].sceneBoundingRect()
v.centerOn(f0.center().x(),(f0.bottom()+f1.top())/2);T.QTest.qWait(120);check()
assert v.annotation_at(v.scene_rect(win.draft_marks(0)[0]["rect"],v.frames[0]).center())[0]=="mask"
assert v.annotation_at(v.scene_rect(win.draft_marks(1)[0]["rect"],v.frames[1]).center())[0]=="mask"
a0,b1=at(0,.25,.93),at(1,.6,.07)
assert v.viewport().rect().contains(a0) and v.viewport().rect().contains(b1),(a0,b1,v.viewport().rect())
win.select_tape("yellow")
drag(a0,b1)
assert win.draft_count()==4 and len(win.draft_marks(0))==2 and len(win.draft_marks(1))==2
# One drag is one undo, removing both page segments.
win.undo_current_tool();check();assert win.draft_count()==2
# Reader-only cover remains excluded; pen is translated to the proper page.
win.saved_masks["0"]=[core.make_mark([.1,.12,.2,.04],"pink")]
win.ink["1"]=[core.make_stroke([[.2,.5],[.5,.6]],"red",.002)]
win.reader_covers["1"]=[{"rect":[.6,.7,.2,.1],"revealed":False}]
original={p:list(win.draft_marks(p)) for p in (0,1)}
sizes=ui.page_pixel_sizes(win.backend)
assert win.draft_count()==2
win.context_card_action();check()
assert len(main.col.notes)==1 and not win.draft_count()
note=main.col.notes[-1];mark=CardMarkup(note["Image"],note["Marks"])
image=G.QImage(str(Path(main.col.media.dir())/mark.images[0]))
width,height,placements=stack_layout(sizes)
assert (image.width(),image.height())==(width,height),(image.width(),image.height(),width,height)
assert "pp. 1–2" in note["Source"]
targets=[m for m in mark.masks if m["role"]=="target"]
assert len(targets)==2 and len(mark.masks)==3 and len(mark.ink)==1
assert targets[0]["tape"]=="white" and targets[1]["tape"]=="blue"
for page,target in enumerate(targets):
    expected=project_mark(original[page][0],placements[page],width,height)
    assert max(abs(x-y) for x,y in zip(target["rect"],expected["rect"]))<1e-6
assert win.saved_masks["0"][-1]==original[0][0] and win.saved_masks["1"][-1]==original[1][0]
assert not any(e["kind"]=="draft" for e in win.undo_history)
# Only page 1 is marked, even though we navigate to page 2 before saving.
win.change_page(0);win.start_underline();win.add_mark([.13,.21,.22,.06])
win.change_page(1);assert win.draft_page_ids()==[0] and win.save_btn.isEnabled()
win.save_card();check()
single=CardMarkup(main.col.notes[-1]["Image"],main.col.notes[-1]["Marks"])
im=G.QImage(str(Path(main.col.media.dir())/single.images[0]))
assert (im.width(),im.height())==sizes[0] and "p. 1" in main.col.notes[-1]["Source"]
assert len([m for m in single.masks if m["role"]=="target"])==1
# Single-page mode navigation also retains drafts, and clearing/undo is global.
win.continuous_scroll.setChecked(False);check()
win.change_page(0);win.start_underline();win.add_mark([.15,.6,.2,.05])
win.change_page(1);win.add_mark([.2,.6,.2,.05])
assert win.draft_page_ids()==[0,1]
win.clear_marks();check();assert not win.draft_count()
win.undo_current_tool();check();assert win.draft_page_ids()==[0,1]
# Failed image rendering leaves the entire unfinished card available for retry.
old_render=win.backend.render
def fail(*args,**kwargs):raise RuntimeError("simulated page render failure")
win.backend.render=fail
win.save_card()
assert warnings and "simulated page render failure" in warnings[-1] and win.draft_page_ids()==[0,1]
assert len(main.col.notes)==2
warnings.clear();win.backend.render=old_render;win.cancel_card()
assert not win.draft_count()
win.close();win.release();win.deleteLater();app.processEvents()
print("Multi-page actual Qt/PDF: separate-page mouse drags, cross-boundary split, group undo, merged full-resolution PNG, exact mask/ink offsets, page-local saved state, single marked page despite navigation, non-continuous drafts, clear/undo and failure preservation verified")
# Mixed page widths, noncontiguous label, memory guard (no allocation).
assert page_label([0,2,3])=="1, 3–4"
w,h,places=stack_layout([(100,80),(60,120)])
assert (w,h,places)==(100,224,[(0,0,100,80),(20,104,60,120)])
try:stack_layout([(4800,4800)]*3);raise AssertionError("oversized composition was not blocked")
except ValueError:pass
print("Mixed page geometry and large image safety limit verified")
