"""Persist excerpt provenance in existing Anki note fields; no schema change."""
from __future__ import annotations
from html.parser import HTMLParser
import re
from .core import valid_rect, mark_parts, make_mark, mark_from_page, crop_pixels

def rect_style(rect):
    if not valid_rect(rect): raise ValueError("잘못된 발췌 영역")
    return ";".join("%s:%.6f%%"%(k,v*100) for k,v in zip(("left","top","width","height"),rect))

def read_rect(style):
    values=dict(re.findall(r"(left|top|width|height)\s*:\s*([0-9.]+)%",style or ""))
    try: r=[float(values[k])/100 for k in ("left","top","width","height")]
    except (KeyError,ValueError): return None
    return r if valid_rect(r) else None

class CardMarkup(HTMLParser):
    def __init__(self, image="", marks=""):
        super().__init__(convert_charrefs=True)
        self.images=[];self.masks=[];self.regions=[];self.origin=None;self.ink=[];self._svg=None
        self.feed(image);self.feed(marks);self.close()
    def handle_starttag(self,tag,attrs):
        a=dict(attrs); classes=(a.get("class") or "").split()
        if tag=="img" and a.get("src"):self.images.append(a["src"])
        if tag=="svg" and "puc-ink" in classes:
            self._svg={"viewbox":a.get("viewbox",""),"paths":[]};self.ink.append(self._svg)
        if tag=="path" and self._svg is not None:self._svg["paths"].append(a)
        if tag!="span":return
        r=read_rect(a.get("style"))
        if "puc-mark" in classes and r:
            self.masks.append(dict(make_mark(r,a.get("data-puc-tape")),role="context" if a.get("data-puc-role")=="context" else "target"))
        if "puc-extracted" in classes and r:
            try: child=int(a.get("data-puc-child-nid",""));index=int(a.get("data-puc-excerpt-index",""))
            except ValueError:return
            if child>0 and index>0:self.regions.append(dict(rect=r,child_nid=child,index=index))
        if "puc-excerpt-origin" in classes:
            try:self.origin=int(a.get("data-puc-parent-nid",""))
            except ValueError:pass
    def handle_startendtag(self,tag,attrs):
        self.handle_starttag(tag,attrs)
    def handle_endtag(self,tag):
        if tag=="svg":self._svg=None

def intersect(a,b):
    x,y=max(a[0],b[0]),max(a[1],b[1])
    r,t=min(a[0]+a[2],b[0]+b[2]),min(a[1]+a[3],b[1]+b[3])
    return [x,y,r-x,t-y] if r>x and t>y else None

def coverage(rect,regions):
    """Exact union area inside rect, not sum of overlaps."""
    clips=[c for r in regions if (c:=intersect(rect,r)) is not None]
    if not clips:return 0.
    xs=sorted({x for a in clips for x in (a[0],a[0]+a[2])})
    total=0.
    for x1,x2 in zip(xs,xs[1:]):
        intervals=sorted((y,y+h) for x,y,w,h in clips if x < x2 and x+w > x1)
        if not intervals:continue
        lo,hi=intervals[0];length=0.
        for a,b in intervals[1:]:
            if a>hi:length+=hi-lo;lo,hi=a,b
            else:hi=max(hi,b)
        total+=(x2-x1)*(length+hi-lo)
    return min(1.,total/(rect[2]*rect[3]))

def pixel_crop(rect,width,height):
    x,y,w,h=crop_pixels(rect,width,height)
    return [x/width,y/height,w/width,h/height]

def inherited_masks(masks,rect,regions,width,height):
    # Only active, not fully delegated masks; context masks become targets.
    result=[]
    for m in masks:
        bounds,_=mark_parts(m)
        if coverage(bounds,regions)>=.99999:continue
        clipped=mark_from_page(m,rect,width,height)
        if clipped:result.append(clipped)
    return result

def region_html(rect,nid,index):
    return '<span class="puc-extracted" data-puc-child-nid="%d" data-puc-excerpt-index="%d" style="%s"></span>'%(int(nid),int(index),rect_style(rect))

def origin_html(parent_nid,rect):
    return '<span class="puc-excerpt-origin" data-puc-parent-nid="%d" style="%s"></span>'%(int(parent_nid),rect_style(rect))
