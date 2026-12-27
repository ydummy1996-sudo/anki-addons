"""Exercise production Qt conversion event-loop logic with real Qt Core/Gui
and a WebEngine double (this Linux runner has no PyQt WebEngine module).
Use optional test_html_native.py for a native bundled WebEngine test.
"""
import os,tempfile
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
try:
    from PyQt6 import QtCore as C, QtGui as G, QtWidgets as W
except ImportError:
    from PyQt5 import QtCore as C, QtGui as G, QtWidgets as W
from test_core import core
from pdf_underline_cards import html_render as h
app=W.QApplication([])
events=[]
class Settings:
    class WebAttribute:
        JavascriptEnabled=1;LocalContentCanAccessRemoteUrls=2;LocalContentCanAccessFileUrls=3
        PrintElementBackgrounds=4;AutoLoadImages=5;LocalStorageEnabled=6;PluginsEnabled=7
    def __init__(self):self.values={}
    def setAttribute(self,attr,value):self.values[attr]=value
class Profile(C.QObject):
    def __init__(self):super().__init__();self.guard=None;events.append("profile")
    def setUrlRequestInterceptor(self,guard):self.guard=guard
class Interceptor(C.QObject):pass
class Request:
    def __init__(self,url):self.url=url;self.blocked=False
    def requestUrl(self):return self.url
    def block(self,v):self.blocked=v
class Page(C.QObject):
    loadFinished=C.pyqtSignal(bool);pdfPrintingFinished=C.pyqtSignal(str,bool);renderProcessTerminated=C.pyqtSignal(int,int)
    class WebAction:Stop=1
    def __init__(self,profile):super().__init__();self.profile=profile;self.s=Settings();events.append("page")
    def settings(self):return self.s
    def load(self,url):
        assert self.acceptNavigationRequest(url,None,True)
        assert not self.acceptNavigationRequest(C.QUrl("https://example.invalid"),None,True)
        self.source=Path(url.toLocalFile())
        for u,allowed in [(url,True),(C.QUrl.fromLocalFile(str(self.source.parent/"image.png")),True),(C.QUrl("https://example.invalid"),False)]:
            request=Request(u);self.profile.guard.interceptRequest(request);assert request.blocked!=allowed
        assert self.s.values[Settings.WebAttribute.JavascriptEnabled]==False
        assert self.s.values[Settings.WebAttribute.LocalContentCanAccessRemoteUrls]==False
        assert self.s.values[Settings.WebAttribute.LocalContentCanAccessFileUrls]==True
        assert self.s.values[Settings.WebAttribute.PrintElementBackgrounds]==True
        C.QTimer.singleShot(0,lambda:self.loadFinished.emit(True))
    def printToPdf(self,dest,layout):
        assert layout.isValid()
        writer=G.QPdfWriter(dest);writer.setPageLayout(layout)
        painter=G.QPainter(writer);painter.drawText(500,500,"fixture");painter.end();del writer
        C.QTimer.singleShot(0,lambda:self.pdfPrintingFinished.emit(dest,True))
    def triggerAction(self,action):events.append("stop")
class Sip:
    @staticmethod
    def delete(obj):events.append(type(obj).__name__)
h._qt_modules=lambda:(C.QUrl,C.QEventLoop,C.QTimer,C.QMarginsF,G.QPageLayout,G.QPageSize,Page,Profile,Settings,Interceptor,Sip)
with tempfile.TemporaryDirectory() as t:
    root=Path(t);source=root/"index.html";source.write_text("<h1>Sample</h1>")
    destination=root/"result.pdf"
    deps,blocked=h.render_qt(source,destination,lambda m:None)
    assert destination.read_bytes().startswith(b"%PDF-")
    assert deps=={str(root/"image.png"):None}
    assert blocked==["https:example.invalid"]
    assert events[-2:]==["StaticPage","Profile"]
print("Qt conversion coordinator: real QEventLoop/QPageLayout, fake WebEngine signals, isolated policy, print background flag, PDF output, cleanup order")
