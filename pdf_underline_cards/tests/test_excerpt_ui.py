"""Real Qt card excerpt reader; fake Anki host and collection."""
import os,sys,types,tempfile
from pathlib import Path
from types import SimpleNamespace
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
try:
    from PyQt6 import QtWidgets as W,QtGui as G,QtCore as C,QtTest as T
except ImportError:
    from PyQt5 import QtWidgets as W,QtGui as G,QtCore as C,QtTest as T
app=W.QApplication([])
root=Path(__file__).resolve().parents[1]
pkg=types.ModuleType("pdf_underline_cards");pkg.__path__=[str(root)];sys.modules[pkg.__name__]=pkg
qt=types.ModuleType("aqt.qt");sys.modules["aqt"]=types.ModuleType("aqt");sys.modules["aqt.qt"]=qt
for lib in (W,G,C):
    for name in dir(lib):
        if name.startswith("Q"):setattr(qt,name,getattr(lib,name))
from test_excerpt import Collection
from pdf_underline_cards import core,anki_store
from pdf_underline_cards.excerpt import ExcerptReader
from pdf_underline_cards.excerpt_core import CardMarkup
td=tempfile.TemporaryDirectory();tmp=Path(td.name)
main=W.QMainWindow();main.pm=SimpleNamespace(profileFolder=lambda:str(tmp));main.col=Collection(tmp)
main.col.decks.all_names_and_ids=lambda:[SimpleNamespace(name="한국사",id=1)]
main.col.decks.current=lambda:dict(id=1)
errors=[]; W.QMessageBox.warning=lambda *a:errors.append(a[-1])
W.QMessageBox.question=lambda *a:W.QMessageBox.StandardButton.Yes
image=G.QImage(1000,800,G.QImage.Format.Format_RGB32);image.fill(G.QColor("white"))
b=C.QBuffer();b.open(C.QIODevice.OpenModeFlag.WriteOnly);image.save(b,"PNG");png=bytes(b.data());b.close()
masks=[core.make_mark([.12,.12,.2,.1],"white"),core.make_mark([.55,.55,.2,.1],"blue")]
ink=core.ink_html([core.make_stroke([[.1,.1],[.4,.4]],"red",.003)],None,1000,800)
nid,_=anki_store.create_card(main.col,1,png,masks,"","","Book",True,ink)
note=main.col.get_note(nid)
card=SimpleNamespace(nid=nid,id=100,did=1,odid=0,_note=note)
scripts=[];main.state="review";main.reviewer=SimpleNamespace(card=card,web=SimpleNamespace(eval=scripts.append))
win=ExcerptReader(main,card);win.show();app.processEvents()
assert win.view.mode=="crop" and win.original.width()==1000
assert win.deck.currentData()==1
win.apply_crop([.05,.05,.40,.40]);app.processEvents()
assert win.crop and win.image.width()==400 and win.image.height()==320
assert len(win.marks)==1 and win.marks[0]["tape"]=="white"
assert win.excerpt_save.isEnabled()
assert win.view.build_context_menu().actions()[0].text()=="발췌 카드 저장 (Enter)"
win.card_action();app.processEvents()
assert not errors,errors
assert len(main.col.notes)==2
assert win.crop is None and win.view.mode=="crop"
entry=CardMarkup(marks=note["Marks"]).regions[0]
assert entry["child_nid"]==2 and entry["index"]==1
assert len(win.view.overlays)==2
assert scripts and "puc-extracted" in scripts[-1]
win.apply_crop([.10,.10,.1,.1]);assert win.crop is None
win.apply_crop([.5,.5,.4,.4]);assert len(win.marks)==1 and win.marks[0]["tape"]=="blue"
hit=win.view.mask_key(win.marks[0],False,win.page)
win.delete_excerpt_mask(hit);assert not win.excerpt_save.isEnabled()
win.undo_current_tool();assert len(win.marks)==1
win.clear_marks();assert not win.excerpt_save.isEnabled()
win.add_mark([.2,.2,.3,.2]);assert win.excerpt_save.isEnabled()
win.save_card();assert len(main.col.notes)==3
assert len(CardMarkup(marks=note["Marks"]).regions)==2
W.QInputDialog.getItem=lambda *a:(a[3][0],True)
win.manage_regions()
assert len(CardMarkup(marks=note["Marks"]).regions)==1 and len(main.col.notes)==3
win.close();win.release();win.deleteLater();app.processEvents()
assert not errors,errors
print("Excerpt Qt: native source image and pen, crop, inherited white mask, context save, persisted two-way links, duplicate blocked, new custom mask, immediate review refresh verified")
