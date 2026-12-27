"""Render local static HTML into immutable PDF snapshots for the PDF reader.

No external browser launches, package installs, online requests, or page JS.
Cache snapshots separately so reader coordinates remain tied to exact PDF bytes.
"""
from __future__ import annotations
import hashlib
import json
import os
import tempfile
import time
from pathlib import Path
from threading import RLock

HTML_EXTENSIONS = {".html", ".htm", ".xhtml"}
DOCUMENT_EXTENSIONS = HTML_EXTENSIONS | {".pdf"}
LOCAL_ASSETS = {".css", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".bmp",
                ".ico", ".avif", ".tif", ".tiff", ".woff", ".woff2", ".ttf", ".otf", ".eot"}
CACHE_SCHEMA = 1  # bump when page layout, print settings, or security policy changes
RENDER_TIMEOUT_MS = 90000
MARGIN_MM = 8


def file_digest(path):
    """None denotes a missing file, including a dependency that may appear later."""
    try:
        with Path(path).open("rb") as f:
            h=hashlib.sha256()
            for block in iter(lambda:f.read(1024*1024),b""):h.update(block)
        return h.hexdigest()
    except FileNotFoundError:
        return None


def is_html(path):
    return Path(path).suffix.lower() in HTML_EXTENSIONS


def atomic_json(path,data):
    temp=None
    try:
        with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=path.parent,
                                         prefix=".html-index-",suffix=".tmp",delete=False) as f:
            temp=Path(f.name);json.dump(data,f,ensure_ascii=False,indent=2)
            f.flush();os.fsync(f.fileno())
        os.replace(temp,path)
    finally:
        if temp is not None:temp.unlink(missing_ok=True)


class LocalResourcePolicy:
    """Track exact content of local resources and deny external/unsafe loads."""
    def __init__(self,source):
        self.source=Path(source).resolve()
        self.root=self.source.parent
        self.dependencies={}
        self.blocked=set()
        self.errors=[]
        self._lock=RLock()

    def permit(self,scheme,local_path="",host="",display=""):
        scheme=str(scheme).lower()
        if scheme=="about" and display=="about:blank":return True
        if scheme=="data" and display.lower().startswith(
            ("data:image/","data:font/","data:application/font-","data:application/x-font","data:application/vnd.ms-fontobject","data:application/octet-stream")
        ):return True
        if scheme=="file" and not host and local_path:
            try:
                requested=Path(os.path.abspath(local_path));p=requested.resolve()
                if p==self.source:return True
                if p.is_relative_to(self.root) and p.suffix.lower() in LOCAL_ASSETS and requested.suffix.lower() in LOCAL_ASSETS:
                    # A missing asset is tracked too, so later creating it invalidates
                    # a previously incomplete snapshot. Do not read unrelated files.
                    with self._lock:
                        if str(requested) not in self.dependencies:
                            self.dependencies[str(requested)]=file_digest(p)
                    return True
            except (ValueError,OSError,RuntimeError) as exc:
                with self._lock:self.errors.append(f"로컬 리소스 확인 실패: {type(exc).__name__}: {exc}")
        # Avoid logging sensitive external URL queries or embedded data.
        with self._lock:
            self.blocked.add(f"{scheme or 'unknown'}:{host or (Path(local_path).name if local_path else '(차단)')}")
        return False

    def report(self):
        with self._lock:
            return dict(self.dependencies),sorted(self.blocked),list(self.errors)


def _qt_modules():
    # Anki includes WebEngine for its reviewer; support both Qt generations.
    try:
        from PyQt6.QtCore import QUrl, QEventLoop, QTimer, QMarginsF
        from PyQt6.QtGui import QPageLayout,QPageSize
        from PyQt6.QtWebEngineCore import (QWebEnginePage,QWebEngineProfile,QWebEngineSettings,
                                         QWebEngineUrlRequestInterceptor)
        from PyQt6 import sip
    except ImportError:
        try:
            from PyQt5.QtCore import QUrl,QEventLoop,QTimer,QMarginsF
            from PyQt5.QtGui import QPageLayout,QPageSize
            from PyQt5.QtWebEngineWidgets import QWebEnginePage,QWebEngineProfile,QWebEngineSettings
            from PyQt5.QtWebEngineCore import QWebEngineUrlRequestInterceptor
            from PyQt5 import sip
        except ImportError as e:
            raise RuntimeError("현재 Anki에서 Qt WebEngine을 불러올 수 없습니다. HTML 자동 변환을 지원하는 데스크톱 Anki가 필요합니다.") from e
    return (QUrl,QEventLoop,QTimer,QMarginsF,QPageLayout,QPageSize,QWebEnginePage,
            QWebEngineProfile,QWebEngineSettings,QWebEngineUrlRequestInterceptor,sip)


def render_qt(source,destination,log):
    """Use an isolated off-the-record Qt WebEngine page. Synchronous wrapper
    around asynchronous load/print operations with a bounded event loop."""
    (QUrl,QEventLoop,QTimer,QMarginsF,QPageLayout,QPageSize,Page,Profile,Settings,Interceptor,sip)=_qt_modules()
    policy=LocalResourcePolicy(source)
    source=Path(source).resolve();destination=Path(destination)

    class Guard(Interceptor):
        def interceptRequest(self,info):
            try:
                url=info.requestUrl()
                scheme=url.scheme()
                display=url.toString() if scheme in ("about","data") else ""
                if not policy.permit(scheme,url.toLocalFile(),url.host(),display):
                    info.block(True)
            except Exception as exc:
                with policy._lock:policy.errors.append(f"요청 보호 오류: {type(exc).__name__}: {exc}")
                info.block(True)

    class StaticPage(Page):
        def acceptNavigationRequest(self,url,kind,isMainFrame):
            if not isMainFrame:return False
            return (url.scheme()=="about" and url.toString()=="about:blank") or (
                url.isLocalFile() and not url.host() and Path(url.toLocalFile()).resolve()==source)
        def createWindow(self,kind):
            return None

    profile=Profile()
    page=None
    guard=None
    loop=QEventLoop()
    deadline=QTimer();deadline.setSingleShot(True)
    settle=QTimer();settle.setSingleShot(True)
    result={"error":None,"done":False,"printing":False,"loaded":False}
    try:
        guard=Guard(profile)
        profile.setUrlRequestInterceptor(guard)
        if hasattr(profile,"downloadRequested"):profile.downloadRequested.connect(lambda item:item.cancel())
        page=StaticPage(profile)
        settings=page.settings()
        attrs=getattr(Settings,"WebAttribute",Settings)
        def setting(name,value,required=False):
            attr=getattr(attrs,name,None)
            if attr is None:
                if required:raise RuntimeError(f"Qt WebEngine 보안 설정을 사용할 수 없습니다: {name}")
                return
            settings.setAttribute(attr,value)
        for name in ("JavascriptEnabled","LocalContentCanAccessRemoteUrls"):
            setting(name,False,True)
        for name in ("JavascriptCanOpenWindows","JavascriptCanAccessClipboard","LocalStorageEnabled",
                     "PluginsEnabled","HyperlinkAuditingEnabled","DnsPrefetchEnabled",
                     "AutoLoadIconsForPage","TouchIconsEnabled","ScreenCaptureEnabled"):
            setting(name,False)
        setting("LocalContentCanAccessFileUrls",True,True)  # interceptor restricts to safe assets below source dir
        setting("PrintElementBackgrounds",True)
        setting("AutoLoadImages",True)
        page_size=QPageSize(getattr(QPageSize,"PageSizeId",QPageSize).A4)
        orientation=getattr(QPageLayout,"Orientation",QPageLayout).Portrait
        unit=getattr(QPageLayout,"Unit",QPageLayout).Millimeter
        layout=QPageLayout(page_size,orientation,QMarginsF(MARGIN_MM,MARGIN_MM,MARGIN_MM,MARGIN_MM),unit)
        if not layout.isValid():raise RuntimeError("HTML 출력 페이지 형식 설정 실패")

        def finish(error=None):
            if result["done"]:return
            result["error"]=error;result["done"]=True;loop.quit()

        def printed(path,ok):
            if not result["printing"]:return
            if not ok:finish("Qt WebEngine PDF 출력 실패")
            else:finish()

        def start_print():
            if result["done"] or result["printing"]:return
            result["printing"]=True
            try:
                log("HTML 정적 렌더링 완료 · PDF 출력 시작 (A4)")
                page.printToPdf(str(destination),layout)
            except Exception as exc:finish(f"PDF 출력 요청 실패: {type(exc).__name__}: {exc}")

        def loaded(ok):
            if result["done"] or result["loaded"]:return
            if not ok:finish("HTML 파일 로딩 실패");return
            result["loaded"]=True
            # Let local CSS/webfonts finish layout after loadFinished. Page
            # scripts stay disabled; no HTML-supplied JS is executed.
            settle.start(400)

        def timeout():finish("HTML 자동 변환 시간 초과 (90초) · 문서 크기 또는 누락된 리소스를 확인하세요.")
        page.loadFinished.connect(loaded)
        page.pdfPrintingFinished.connect(printed)
        if hasattr(page,"renderProcessTerminated"):
            page.renderProcessTerminated.connect(lambda status,code:finish(f"HTML 렌더러 종료 · status={status} · code={code}"))
        settle.timeout.connect(start_print)
        deadline.timeout.connect(timeout)
        deadline.start(RENDER_TIMEOUT_MS)
        page.load(QUrl.fromLocalFile(str(source)))
        if not result["done"]:
            (loop.exec if hasattr(loop,"exec") else loop.exec_)()
        if result["error"]:raise RuntimeError(result["error"])
        if not destination.is_file():raise RuntimeError("HTML 렌더러가 PDF 파일을 생성하지 않았습니다.")
        with destination.open("rb") as f:
            if f.read(5)!=b"%PDF-":raise RuntimeError("HTML 변환 결과가 유효한 PDF가 아닙니다.")
        deps,blocked,errors=policy.report()
        if errors:raise RuntimeError("HTML 로컬 리소스 보호 오류:\n"+"\n".join(errors))
        return deps,blocked
    finally:
        settle.stop();deadline.stop()
        # Close the private page before its profile. Never touch Anki's normal
        # reviewer webview/profile.
        if page is not None:
            try:
                action=getattr(getattr(Page,"WebAction",Page),"Stop")
                page.triggerAction(action)
            except Exception:pass
            try:sip.delete(page)
            except Exception:pass
        try:sip.delete(profile)
        except Exception:pass


def _valid_snapshot(entry,source_hash,cache,source):
    if not isinstance(entry,dict) or entry.get("schema")!=CACHE_SCHEMA or entry.get("source_sha256")!=source_hash:return False
    revision=entry.get("revision","")
    if not isinstance(revision,str) or len(revision)!=64 or any(c not in "0123456789abcdef" for c in revision):return False
    dependencies=entry.get("dependencies",{})
    if not isinstance(dependencies,dict):return False
    try:
        for p,digest in dependencies.items():
            resolved=Path(p).resolve()
            if not resolved.is_relative_to(source.parent) or resolved.suffix.lower() not in LOCAL_ASSETS:return False
            if file_digest(resolved)!=digest:return False
        pdf=cache/(revision+".pdf")
        return pdf.is_file() and file_digest(pdf)==revision
    except (OSError,TypeError,ValueError,RuntimeError):return False


def prepare_html(path,cache,log,renderer=None):
    """Return immutable PDF path, revision digest, and user-facing diagnostics.
    Match earlier snapshots too: if the HTML is reverted, its prior masks can return.
    """
    source=Path(path).resolve()
    if not is_html(source) or not source.is_file():raise FileNotFoundError(f"HTML 파일이 없습니다: {source}")
    cache=Path(cache)/"html_snapshots";cache.mkdir(parents=True,exist_ok=True)
    index=cache/(hashlib.sha256(str(source).encode("utf-8")).hexdigest()+".json")
    source_hash=file_digest(source)
    if source_hash is None:raise FileNotFoundError(source)
    entries=[]
    if index.is_file():
        try:
            data=json.loads(index.read_text(encoding="utf-8"))
            if data.get("source")==str(source) and isinstance(data.get("entries"),list):entries=data["entries"]
        except (ValueError,OSError,AttributeError):log("HTML 변환 캐시 인덱스 손상 · 원본을 다시 변환합니다.")
    for entry in reversed(entries):
        if _valid_snapshot(entry,source_hash,cache,source):
            revision=entry["revision"]
            log(f"HTML 캐시 재사용 · sha256={revision} · local assets={len(entry['dependencies'])}")
            return cache/(revision+".pdf"),revision,dict(entry,cache_hit=True)
    fd,tmp=tempfile.mkstemp(prefix=".html-render-",suffix=".pdf",dir=cache);os.close(fd);temp=Path(tmp)
    try:
        log(f"HTML 변환 시작 · {source} · sha256={source_hash}")
        deps,blocked=(renderer or render_qt)(source,temp,log)
        # Prevent marrying coordinates to content that was edited during conversion.
        if file_digest(source)!=source_hash or any(file_digest(p)!=h for p,h in deps.items()):
            raise RuntimeError("HTML 또는 연결된 리소스가 변환 중 변경되었습니다. 저장한 뒤 다시 열어 주세요.")
        with temp.open("rb") as f:
            if f.read(5)!=b"%PDF-":raise RuntimeError("HTML 변환 결과 PDF 헤더가 올바르지 않습니다.")
        revision=file_digest(temp)
        pdf=cache/(revision+".pdf")
        if pdf.exists() and file_digest(pdf)==revision:temp.unlink()
        else:os.replace(temp,pdf)
        entry={"schema":CACHE_SCHEMA,"source_sha256":source_hash,"revision":revision,
               "dependencies":deps,"blocked":blocked,"missing":[p for p,h in deps.items() if h is None],
               "created_at":int(time.time())}
        atomic_json(index,{"source":str(source),"entries":entries+[entry]})
        log(f"HTML PDF 스냅샷 저장 · {pdf.name} · local assets={len(deps)} · blocked={len(blocked)} · missing={len(entry['missing'])}")
        for message in blocked:log("HTML 리소스 차단 · "+message)
        for missing in entry["missing"]:log("HTML 로컬 리소스 없음 · "+missing)
        return pdf,revision,dict(entry,cache_hit=False)
    finally:
        temp.unlink(missing_ok=True)


def document_state_key(path,revision=None):
    return "html:"+str(path)+"#"+revision if revision else str(path)
