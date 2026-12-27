"""Full-resolution multi-page card geometry and composition.

Only pages with new masks are included, in document order. Page-local masks,
saved context masks and pen strokes are translated to the stacked image.
"""
from __future__ import annotations
from .core import make_mark, mark_parts, context_mark, ink_html

PAGE_GAP=24
MAX_PIXELS=64_000_000
MAX_SIDE=30_000

def stack_layout(sizes,gap=PAGE_GAP):
    if not sizes or any(w<=0 or h<=0 for w,h in sizes):raise ValueError("페이지 이미지 크기 오류")
    width=max(w for w,h in sizes)
    height=sum(h for w,h in sizes)+gap*(len(sizes)-1)
    if width>MAX_SIDE or height>MAX_SIDE or width*height>MAX_PIXELS:
        raise ValueError("한 카드의 이미지가 너무 큽니다. 일부 페이지를 별도 카드로 저장하세요. 작성 마스크는 유지됩니다.")
    y=0;placements=[]
    for w,h in sizes:
        placements.append(((width-w)//2,y,w,h));y+=h+gap
    return width,height,placements

def project_mark(mark,placement,width,height):
    (x,y,w,h),tape=mark_parts(mark)
    ox,oy,pw,ph=placement
    return make_mark([(ox+x*pw)/width,(oy+y*ph)/height,w*pw/width,h*ph/height],tape)

def project_stroke(stroke,placement,width,height):
    ox,oy,pw,ph=placement
    return {"points":[[(ox+x*pw)/width,(oy+y*ph)/height] for x,y in stroke["points"]],
            "color":stroke["color"],"width":stroke["width"]*min(pw,ph)/min(width,height)}

def compose_pages(images,previous,drafts,inks):
    """Return PNG-ready QImage plus combined masks and scalable pen markup."""
    from aqt.qt import QImage,QPainter,QPoint,QColor
    sizes=[(im.width(),im.height()) for im in images]
    width,height,placements=stack_layout(sizes)
    image=QImage(width,height,QImage.Format.Format_RGB32)
    if image.isNull():raise MemoryError("여러 페이지 카드 이미지 메모리 할당 실패")
    image.fill(QColor("#dddddd"))
    painter=QPainter(image)
    contexts=[];targets=[];strokes=[]
    try:
        if not painter.isActive():raise RuntimeError("여러 페이지 이미지 결합 실패")
        for im,placement,saved,new,pen in zip(images,placements,previous,drafts,inks):
            x,y,w,h=placement
            painter.drawImage(QPoint(x,y),im)
            contexts.extend(context_mark(project_mark(m,placement,width,height)) for m in saved)
            targets.extend(project_mark(m,placement,width,height) for m in new)
            strokes.extend(project_stroke(s,placement,width,height) for s in pen)
    finally:painter.end()
    return image,contexts,targets,ink_html(strokes,None,width,height)

def page_label(pages):
    """Human-facing 1-based labels, including nonadjacent selected pages."""
    nums=[p+1 for p in sorted(pages)]
    groups=[];start=last=nums[0]
    for v in nums[1:]:
        if v==last+1:last=v
        else:groups.append(str(start) if start==last else f"{start}–{last}");start=last=v
    groups.append(str(start) if start==last else f"{start}–{last}")
    return ", ".join(groups)
