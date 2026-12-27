"""PDF renderer with several optional backends. No automatic package installs."""
from __future__ import annotations
import hashlib, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

MAX_DIM = 4800

def run(cmd,timeout=60):
    p=subprocess.run([str(s) for s in cmd],capture_output=True,text=True,timeout=timeout,
                     env={**os.environ,"LC_ALL":"C"})
    if p.returncode:
        raise RuntimeError(f"Command: {cmd[0]}\nExit: {p.returncode}\n{p.stderr}\n{p.stdout}")
    return p.stdout.strip()

class QtPdf:
    name="Qt PDF"
    def __init__(self,path):
        from aqt.qt import QSize
        try: from PyQt6.QtPdf import QPdfDocument
        except ImportError: from PyQt5.QtPdf import QPdfDocument
        self.QSize=QSize
        self.doc=QPdfDocument(None)
        error=self.doc.load(str(path))
        if self.doc.pageCount()<1:
            raise RuntimeError(f"QtPdf load: {error}, status={self.doc.status()}")
        self.count=self.doc.pageCount()
    def render(self,index,max_dim=MAX_DIM):
        s=self.doc.pagePointSize(index)
        scale=max_dim/max(s.width(),s.height())
        im=self.doc.render(index,self.QSize(max(1,round(s.width()*scale)),max(1,round(s.height()*scale))))
        if im.isNull(): raise RuntimeError("Qt PDF returned empty image")
        return im
    def extract_text(self,index,rect):
        from aqt.qt import QPointF
        size=self.doc.pagePointSize(index);x,y,w,h=rect
        selection=self.doc.getSelection(index,QPointF(x*size.width(),y*size.height()),QPointF((x+w)*size.width(),(y+h)*size.height()))
        return selection.text()
    def page_sizes(self):
        return [(self.doc.pagePointSize(i).width(),self.doc.pagePointSize(i).height()) for i in range(self.count)]
    def close(self): self.doc.close()

class MuPdf:
    name="PyMuPDF"
    def __init__(self,path):
        import fitz
        self.fitz=fitz
        self.doc=fitz.open(str(path))
        try:
            if self.doc.needs_pass: raise RuntimeError("Password-protected PDF")
            self.count=len(self.doc)
            if not self.count: raise RuntimeError("Empty PDF")
        except Exception:
            self.doc.close(); raise
    def render(self,index,max_dim=MAX_DIM):
        p=self.doc[index]
        scale=max_dim/max(p.rect.width,p.rect.height)
        return p.get_pixmap(matrix=self.fitz.Matrix(scale,scale),alpha=False).tobytes("png")
    def extract_text(self,index,rect):
        p=self.doc[index];x,y,w,h=rect
        a=self.fitz.Rect(x*p.rect.width,y*p.rect.height,(x+w)*p.rect.width,(y+h)*p.rect.height)
        if p.rotation:a=a*p.derotation_matrix
        return p.get_text("text",clip=a,sort=True)
    def page_sizes(self):
        return [(self.doc[i].rect.width,self.doc[i].rect.height) for i in range(self.count)]
    def close(self): self.doc.close()

class Pdfium:
    name="PDFium"
    def __init__(self,path):
        import pypdfium2 as pdfium
        self.doc=pdfium.PdfDocument(str(path))
        self.count=len(self.doc)
        if not self.count:
            self.doc.close(); raise RuntimeError("Empty PDF")
    def render(self,index,max_dim=MAX_DIM):
        import io
        p=self.doc[index]
        try:
            scale=max_dim/max(p.get_size())
            bitmap=p.render(scale=scale)
            try:
                b=io.BytesIO(); bitmap.to_pil().save(b,format="PNG"); return b.getvalue()
            finally: bitmap.close()
        finally: p.close()
    def extract_text(self,index,rect):
        page=self.doc[index]
        try:
            textpage=page.get_textpage()
            try:
                pw,ph=page.get_size();x,y,w,h=rect
                return textpage.get_text_bounded(left=x*pw,bottom=(1-y-h)*ph,right=(x+w)*pw,top=(1-y)*ph)
            finally:textpage.close()
        finally:page.close()
    def page_sizes(self):
        sizes=[]
        for i in range(self.count):
            page=self.doc[i]
            try:sizes.append(tuple(page.get_size()))
            finally:page.close()
        return sizes
    def close(self): self.doc.close()

def swift_renderer(cache):
    if sys.platform!="darwin":raise RuntimeError("macOS only")
    src=Path(__file__).with_name("pdfkit_render.swift")
    digest=hashlib.sha256(src.read_bytes()).hexdigest()[:12]
    cache=Path(cache);cache.mkdir(parents=True,exist_ok=True)
    exe=cache/f"puc_pdf_{digest}"
    if not exe.is_file():
        with tempfile.TemporaryDirectory(dir=cache) as td:
            dest=Path(td)/"renderer"
            run(["/usr/bin/xcrun","swiftc",src,"-o",dest],timeout=120)
            os.replace(dest,exe)
    return exe

class SwiftPdf:
    name="macOS CoreGraphics (native)"
    def __init__(self,path,cache):
        if sys.platform!="darwin": raise RuntimeError("macOS only")
        self.exe=swift_renderer(cache)
        self.path=path
        self.count=int(run([self.exe,"info",path]))
        if self.count<1: raise RuntimeError("Empty PDF")
    def render(self,index,max_dim=MAX_DIM):
        with tempfile.TemporaryDirectory() as d:
            dest=Path(d)/"page.png"
            run([self.exe,"render",self.path,index+1,dest,max_dim])
            return dest.read_bytes()
    def extract_text(self,index,rect):
        return run([self.exe,"text",self.path,index+1,*rect])
    def page_sizes(self):
        return [tuple(map(float,line.split())) for line in run([self.exe,"sizes",self.path]).splitlines()]
    def close(self): pass

class Poppler:
    name="Poppler"
    def __init__(self,path):
        self.path=path
        self.info=shutil.which("pdfinfo")
        self.exe=shutil.which("pdftoppm")
        if not self.info or not self.exe:
            for prefix in ("/opt/homebrew/bin","/usr/local/bin"):
                if (Path(prefix)/"pdfinfo").is_file() and (Path(prefix)/"pdftoppm").is_file():
                    self.info=str(Path(prefix)/"pdfinfo"); self.exe=str(Path(prefix)/"pdftoppm"); break
        if not self.info or not self.exe: raise RuntimeError("pdfinfo/pdftoppm not installed")
        match=re.search(r"^Pages:\s+(\d+)",run([self.info,path]),re.M)
        if not match: raise RuntimeError("Cannot get page count")
        self.count=int(match.group(1))
        if self.count<1: raise RuntimeError("Empty PDF")
    def render(self,index,max_dim=MAX_DIM):
        with tempfile.TemporaryDirectory() as d:
            prefix=Path(d)/"page"
            run([self.exe,"-f",index+1,"-l",index+1,"-singlefile","-scale-to",max_dim,"-png",self.path,prefix])
            return prefix.with_suffix(".png").read_bytes()
    def extract_text(self,index,rect):
        exe=shutil.which("pdftotext") or str(Path(self.exe).with_name("pdftotext"))
        pw,ph=self.page_sizes()[index];x,y,w,h=rect
        return run([exe,"-f",index+1,"-l",index+1,"-r",72,"-x",round(x*pw),"-y",round(y*ph),"-W",max(1,round(w*pw)),"-H",max(1,round(h*ph)),"-layout",self.path,"-"])
    def page_sizes(self):
        data=run([self.info,"-f",1,"-l",self.count,"-box",self.path])
        dims={int(i):(float(w),float(h)) for i,w,h in re.findall(r"Page\s+(\d+)\s+size:\s+([\d.]+) x ([\d.]+)",data)}
        rotations={int(i):int(r) for i,r in re.findall(r"Page\s+(\d+)\s+rot:\s+(\d+)",data)}
        if len(dims)!=self.count:
            raise RuntimeError("PDF page geometry unavailable")
        return [dims[i][::-1] if rotations.get(i,0)%180==90 else dims[i] for i in range(1,self.count+1)]
    def close(self): pass

def ocr_png(png,cache):
    """Optional offline OCR; no package downloads and no network calls."""
    errors=[]
    with tempfile.TemporaryDirectory() as td:
        path=Path(td)/"region.png";path.write_bytes(png)
        if sys.platform=="darwin":
            try:
                return run([swift_renderer(cache),"ocr",path],timeout=60),"macOS Vision OCR"
            except Exception as e:errors.append("Vision: "+str(e))
        exe=shutil.which("tesseract")
        if not exe:
            for candidate in ("/opt/homebrew/bin/tesseract","/usr/local/bin/tesseract"):
                if Path(candidate).is_file():exe=candidate;break
        if exe:
            try:
                langs=run([exe,"--list-langs"]).splitlines()
                selected="+".join(lang for lang in ("kor","eng") if lang in langs)
                if not selected:raise RuntimeError("Korean/English OCR language data not found")
                return run([exe,path,"stdout","-l",selected,"--psm",6],timeout=60),"Tesseract OCR ("+selected+")"
            except Exception as e:errors.append("Tesseract: "+str(e))
    raise RuntimeError("로컬 OCR을 사용할 수 없습니다. "+("; ".join(errors) if errors else "OCR 엔진 없음"))

def page_pixel_sizes(backend):
    sizes=backend.page_sizes()
    if len(sizes)!=backend.count:raise ValueError("Invalid PDF page geometry count")
    result=[]
    for w,h in sizes:
        if not (0<w and 0<h):raise ValueError("Invalid PDF page dimensions")
        scale=MAX_DIM/max(w,h)
        result.append((max(1,round(w*scale)),max(1,round(h*scale))))
    return result

def open_pdf(path,cache,log):
    path=Path(path)
    if not path.is_file(): raise FileNotFoundError(path)
    errors=[]
    for cls,args in ((QtPdf,()),(MuPdf,()),(Pdfium,()),(Poppler,()),(SwiftPdf,(cache,))):
        backend=None
        try:
            backend=cls(path,*args)
            first=backend.render(0)
            if first is None or isinstance(first,bytes) and not first.startswith(b"\x89PNG"):
                raise RuntimeError("PDF renderer returned invalid image")
            log(f"PDF backend: {backend.name}; pages={backend.count}; path={path}")
            return backend,first
        except Exception as e:
            if backend:
                try: backend.close()
                except Exception: pass
            errors.append(f"{cls.name}: {type(e).__name__}: {e}")
            log(errors[-1])
    raise RuntimeError("PDF 렌더러를 사용할 수 없습니다.\n"+"\n".join(errors))
