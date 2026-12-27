"""Actual Qt UI and PDF renderer; the HTML-to-PDF adapter is a test double.
Tests open/reopen/change/revert, save Anki note, no cross-version masks.
"""
import os,sys,types,tempfile
from pathlib import Path
from types import SimpleNamespace
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
try:
    from PyQt6 import QtWidgets as W,QtGui as G,QtCore as C
except ImportError:
    from PyQt5 import QtWidgets as W,QtGui as G,QtCore as C
app=W.QApplication([])
root=Path(__file__).resolve().parents[1]
pkg=types.ModuleType("pdf_underline_cards");pkg.__path__=[str(root)];sys.modules[pkg.__name__]=pkg
qt=types.ModuleType("aqt.qt");sys.modules["aqt"]=types.ModuleType("aqt");sys.modules["aqt.qt"]=qt
for lib in (W,G,C):
    for name in dir(lib):
        if name.startswith("Q"):setattr(qt,name,getattr(lib,name))
from test_excerpt import Collection
from pdf_underline_cards import ui,html_render
td=tempfile.TemporaryDirectory();temp=Path(td.name)
main=W.QMainWindow();main.pm=SimpleNamespace(profileFolder=lambda:str(temp));main.col=Collection(temp)
main.col.decks.all_names_and_ids=lambda:[SimpleNamespace(name="HTML 테스트",id=1)]
main.col.decks.current=lambda:dict(id=1);main.reset=lambda:None
warnings=[];W.QMessageBox.warning=lambda *a:warnings.append(a[-1])
W.QMessageBox.question=lambda *a:W.QMessageBox.StandardButton.Yes
source=temp/"문제.HTML";source.write_text("<h1>First</h1>")
css=temp/"theme.css";css.write_text("body {color: blue}")
calls=[]
def pdf_render(source,destination,log):
    calls.append(source.read_text())
    writer=G.QPdfWriter(str(destination))
    p=G.QPainter(writer)
    p.drawText(400,400,source.read_text())
    writer.newPage();p.drawText(500,500,"second page")
    p.end();del writer
    return {str(css):html_render.file_digest(css)},[]
ui.prepare_html=lambda p,c,l:html_render.prepare_html(p,c,l,pdf_render)
win=ui.ReaderWindow(main);win.show();app.processEvents()
assert "HTML" in win.open_btn.text() and "HTML" in win.pick_btn.text()
mime=C.QMimeData();mime.setUrls([C.QUrl.fromLocalFile(str(source))])
assert ui.pdf_from_drop(mime)==str(source)
win.open_path(str(source));app.processEvents()
assert not warnings,warnings
assert win.path==str(source) and win.backend.count==2 and win.html_revision
assert win.recent.currentData()==str(source)
first=win.html_revision
assert "HTML 열기 완료" in win.status_label.text()
assert calls==["<h1>First</h1>"]
win.start_underline();win.add_mark([.15,.15,.2,.08]);win.save_card();app.processEvents()
assert not warnings,warnings
assert len(main.col.notes)==1
note=main.col.notes[0]
assert "문제.HTML" in note["Source"]
assert len(win.page_saved_masks())==1
assert win.state["docs"][html_render.document_state_key(str(source),first)]["saved_masks"]
win.open_path(str(source));assert len(calls)==1 and len(win.page_saved_masks())==1
source.write_text("<h1>Changed</h1>")
win.open_path(str(source));app.processEvents()
assert win.html_revision!=first and not win.page_saved_masks()
assert "변경 감지" in win.status_label.text() and len(calls)==2
changed=win.html_revision
source.write_text("<h1>First</h1>")
win.open_path(str(source));assert win.html_revision==first and len(win.page_saved_masks())==1 and len(calls)==2
# Conversion errors preserve existing reader and all previous state.
source.write_text("<h1>Broken</h1>")
def fail(*_):raise RuntimeError("forced conversion failure")
ui.prepare_html=fail
win.open_path(str(source));assert warnings and "forced conversion failure" in warnings[-1]
assert win.html_revision==first and len(win.page_saved_masks())==1 and win.backend.count==2
warnings.clear()
# A normal PDF opens without referencing the HTML snapshot.
p=temp/"normal.pdf"
writer=G.QPdfWriter(str(p));painter=G.QPainter(writer);painter.drawText(100,100,"normal");painter.end();del writer
win.open_path(str(p));assert win.html_revision is None and win.path==str(p) and not win.page_saved_masks()
assert len(main.col.notes)==1 and not warnings
win.close();win.release();win.deleteLater();app.processEvents()
print("Actual Qt reader/PDF: HTML open/drop/recent, 2 pages, mask/card creation, cache, changed/reverted source, failure preservation, regular PDF isolation verified")
