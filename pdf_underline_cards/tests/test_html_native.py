"""Native PyQt WebEngine test. Run with a desktop Anki/PyQt environment.
Skip when the optional WebEngine binding is missing.
"""
import tempfile,os
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from test_core import core,render
from pdf_underline_cards import html_render as h
try:
    h._qt_modules()
except RuntimeError:
    print("SKIP: native PyQt WebEngine binding unavailable")
    raise SystemExit(0)
try:
    from PyQt6.QtWidgets import QApplication
except ImportError:
    from PyQt5.QtWidgets import QApplication
app=QApplication([])
with tempfile.TemporaryDirectory() as t:
    root=Path(t);source=root/"exam.html"
    (root/"theme.css").write_text("@page{size:A4;margin:8mm}article{break-after:page}article:last-child{break-after:auto}.q{background:#d5e7fa;padding:20px}")
    source.write_text("""<!DOCTYPE html><meta charset="utf-8"><link rel="stylesheet" href="theme.css">
    <article><h1>HTML question one</h1><p class="q">first answer</p></article>
    <article><h1>HTML question two</h1><p class="q">second answer</p></article>
    <script>document.body.innerHTML='SCRIPT RAN';</script>""",encoding="utf-8")
    p,d,meta=h.prepare_html(source,root,print)
    assert not meta["cache_hit"]
    backend,_=render.open_pdf(p,root,print)
    try:
        assert backend.count==2
        assert "first answer" in backend.extract_text(0,[0,0,1,1])
        assert "SCRIPT RAN" not in backend.extract_text(0,[0,0,1,1])
        assert "second answer" in backend.extract_text(1,[0,0,1,1])
    finally:backend.close()
    assert h.prepare_html(source,root,print)[1]==d
    assert str(root/"theme.css") in meta["dependencies"]
print("Native PyQt WebEngine: local CSS, 2 pages, original text, page JS disabled, stable PDF cache")
