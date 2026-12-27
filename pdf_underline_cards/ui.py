from __future__ import annotations
import logging, platform, sys, traceback, time, bisect, math
from logging.handlers import RotatingFileHandler
from pathlib import Path
from aqt.qt import (
    Qt, QStackedWidget, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QSplitter, QLabel,
    QPushButton, QToolButton, QComboBox, QSpinBox, QCheckBox, QLineEdit,
    QPlainTextEdit, QGraphicsView, QGraphicsScene, QGraphicsPixmapItem,
    QPixmap, QImage, QPainter, QPainterPath, QGraphicsItem, QGraphicsPathItem, QRectF, QRect, QPoint, QPointF, QColor, QPen, QBrush,
    QFileDialog, QMessageBox, QBuffer, QIODevice, QAction, QKeySequence,
    QApplication, QTimer, QGroupBox, QFrame, QShortcut, QFont, QMenu, QIcon, QCursor, QEvent, QTransform, QDialog, QDialogButtonBox,
)
from .core import VERSION, crop_pixels, rect_normalize, valid_rect, load_state, save_state, TAPES, DEFAULT_TAPE, tape_key, mark_parts, make_mark, mark_to_page, mark_from_page, context_mark, PEN_COLORS, DEFAULT_PEN_COLOR, make_stroke, stroke_pixels, stroke_hit, ink_html
from .render import open_pdf, page_pixel_sizes, MAX_DIM, ocr_png
from .html_render import DOCUMENT_EXTENSIONS, is_html, prepare_html, document_state_key
from .anki_store import create_card
from .multipage import compose_pages, stack_layout, page_label
from .shortcuts import READER_BINDINGS, route_reader

def pdf_from_drop(mime):
    if not mime.hasUrls(): return None
    urls=mime.urls()
    if len(urls)!=1 or not urls[0].isLocalFile(): return None
    path=Path(urls[0].toLocalFile())
    return str(path) if path.suffix.lower() in DOCUMENT_EXTENSIONS and path.is_file() else None


def mouse_point(e):
    return e.position().toPoint() if hasattr(e, "position") else e.pos()


def tape_pattern(key):
    _, base, pattern, style = TAPES[tape_key(key)]
    if pattern is None:
        return None
    brush_style = Qt.BrushStyle.BDiagPattern if style == "stripe" else Qt.BrushStyle.Dense6Pattern
    return QBrush(QColor(pattern), brush_style)

def tape_icon(key):
    _, base, _, _ = TAPES[tape_key(key)]
    pix=QPixmap(28,16)
    pix.fill(QColor(base))
    pattern=tape_pattern(key)
    if pattern is not None:
        p=QPainter(pix)
        try: p.fillRect(pix.rect(), pattern)
        finally: p.end()
    return QIcon(pix)

BOOKMARK_ACTIONS = {
    "cover": ("흰색 가림막", "toggle_cover_mode"),
    **{"mask:"+key: ("흰색 마스크" if key=="white" else label+" 마스크", None) for key,(label,*_) in TAPES.items()},
    "pen": ("펜", "toggle_pen_mode"), "eraser": ("펜 지우개", "toggle_eraser_mode"),
    "reveal_masks": ("마스크 전체 공개 / 다시 가리기", "toggle_reveal"),
    "reveal_covers": ("가림막 전체 공개 / 다시 가리기", "toggle_covers_revealed"),
    "delete": ("저장 마스크 삭제 모드", "toggle_delete_mode"),
    "undo": ("현재 작업 되돌리기", "undo_current_tool"),
    "undo_delete": ("마스크 삭제 되돌리기", "undo_saved_delete"),
    "copy": ("선택한 글자 복사", "copy_selection"),
    "continuous": ("연속 스크롤", "toggle_continuous"),
    "prev": ("이전 페이지", "previous_page"), "next": ("다음 페이지", "next_page"),
    "minimize": ("리더 최소화", "minimize_reader"), "full": ("전체 화면", "toggle_full"),
    "zoom_in": ("확대", "zoom_in_key"), "zoom_out": ("축소", "zoom_out_key"),
    "hand": ("손바닥 (H)", "hand_mode"),
    "selection": ("영역 선택 (R)", "selection_mode"), "cancel": ("카드 작성 취소", "cancel_card"), "crop": ("문제 영역 지정", "start_crop"),
}
DEFAULT_BOOKMARKS=["mask:white","cover","mask:yellow","mask:blue","reveal_masks","reveal_covers","pen","eraser","copy","undo"]

class DeckComboBox(QComboBox):
    """Read the current collection immediately before presenting deck choices."""
    def __init__(self,refresh,parent=None):
        super().__init__(parent)
        self._refresh=refresh
        if hasattr(self,"setPlaceholderText"):self.setPlaceholderText("덱 선택")

    def showPopup(self):
        self._refresh()
        super().showPopup()


class PageView(QGraphicsView):
    def __init__(self,owner):
        super().__init__(owner)
        self.owner=owner
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.scene_obj=QGraphicsScene(self)
        self.setScene(self.scene_obj)
        self.setBackgroundBrush(QColor("#35383d"))
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setMouseTracking(True)
        self.viewport().grabGesture(Qt.GestureType.PinchGesture)
        self.pix=None; self.overlays=[]; self.preview=None; self.extra_previews=[]; self.start=None
        self.ink_items=[]; self.pen_points=None; self.pen_preview=None; self.erasing=False
        self.cover_items=[];self.text_item=None;self.selection_item=None;self.selection=None;self.pan_start=None;self.middle_start=None;self.hand_drag=None
        self.continuous=False;self.frames=[];self.tops=[];self.pictures={};self.other_annotations={}
        self.render_failed=set();self.layout_busy=False;self.track_scroll=False
        self.render_timer=QTimer(self);self.render_timer.setSingleShot(True)
        self.render_timer.timeout.connect(self.refresh_continuous)
        self.verticalScrollBar().valueChanged.connect(self.scroll_changed)
        self.horizontalScrollBar().valueChanged.connect(self.scroll_changed)
        self.mode="pan"; self.fit_mode="width"
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        self.setRenderHint(QPainter.RenderHint.Antialiasing,True)
        self.set_mode("pan")

    def dragEnterEvent(self,e): self.owner.dragEnterEvent(e)
    def dragMoveEvent(self,e): self.owner.dragMoveEvent(e)
    def dropEvent(self,e): self.owner.dropEvent(e)

    def set_mode(self,mode):
        self.mode=mode; self.start=None; self.pan_start=None; self.hand_drag=None; self.middle_start=None; self.remove_preview(); self.reset_pen_gesture()
        self.clear_selection()
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setCursor(Qt.CursorShape.OpenHandCursor if mode=="hand" else Qt.CursorShape.CrossCursor)

    def clear_scene(self):
        self.render_timer.stop()
        self.track_scroll=False;self.layout_busy=True
        self.scene_obj.clear()
        self.owner.selected_text="";self.owner.text_rect=None;self.owner.text_page=None
        self.frames=[];self.tops=[];self.pictures={};self.other_annotations={};self.render_failed=set()
        self.cover_items=[];self.text_item=None;self.selection_item=None;self.selection=None;self.pan_start=None;self.middle_start=None;self.hand_drag=None
        self.pix=None;self.overlays=[];self.preview=None;self.extra_previews=[];self.start=None
        self.ink_items=[];self.pen_points=None;self.pen_preview=None;self.erasing=False

    def set_image(self,image):
        self.clear_scene()
        self.continuous=False
        self.pix=None; self.overlays=[]; self.preview=None; self.start=None
        self.ink_items=[]; self.pen_points=None; self.pen_preview=None; self.erasing=False
        if image is None or image.isNull():
            self.layout_busy=False;return
        self.pix=self.scene_obj.addPixmap(QPixmap.fromImage(image))
        self.pix.setZValue(0)
        self.pix.setShapeMode(QGraphicsPixmapItem.ShapeMode.BoundingRectShape)
        self.pix.setFlag(QGraphicsItem.GraphicsItemFlag.ItemClipsChildrenToShape,True)
        self.scene_obj.setSceneRect(self.pix.boundingRect())
        self.redraw_ink(); self.redraw_marks()
        self.layout_busy=False;self.fit("width")

    def set_continuous(self,sizes,image):
        self.clear_scene()
        self.continuous=True
        page=self.owner.page
        width=max(w for w,h in sizes)
        y=0
        for w,h in sizes:
            frame=self.scene_obj.addRect(QRectF(0,0,w,h),QPen(Qt.PenStyle.NoPen),QBrush(QColor("#ffffff")))
            frame.setPos((width-w)/2,y);frame.setZValue(0)
            frame.setFlag(QGraphicsItem.GraphicsItemFlag.ItemClipsChildrenToShape,True)
            self.frames.append(frame);self.tops.append(y)
            y+=h+36
        self.scene_obj.setSceneRect(QRectF(0,0,width,max(1,y-36)))
        self.pix=self.frames[page]
        if image is not None and not image.isNull():self.set_page_picture(page,image,MAX_DIM)
        self.redraw_ink();self.redraw_marks()
        self.layout_busy=False;self.fit("width")
        self.scroll_to_page(page)
        self.schedule_continuous()

    def page_at(self,point):
        if not self.continuous:return self.owner.page if self.pix and self.pix.sceneBoundingRect().contains(point) else None
        i=bisect.bisect_right(self.tops,point.y())-1
        if 0<=i<len(self.frames) and self.frames[i].sceneBoundingRect().contains(point):return i
        return None

    def center_page(self):
        if not self.frames:return self.owner.page
        y=self.mapToScene(self.viewport().rect().center()).y()
        i=max(0,min(len(self.frames)-1,bisect.bisect_right(self.tops,y)-1))
        if i+1<len(self.frames) and y>(self.frames[i].sceneBoundingRect().bottom()+self.tops[i+1])/2:i+=1
        return i

    def select_at(self,point,notify=True):
        if not self.continuous:return True
        page=self.page_at(point)
        if page is None:return False
        if page!=self.owner.page:self.activate_page(page)
        return True

    def activate_page(self,page):
        if not self.continuous or page==self.owner.page:return
        old=self.owner.page
        for items in (self.overlays,self.ink_items,self.cover_items):
            for it in items:self.scene_obj.removeItem(it)
        self.overlays=[];self.ink_items=[];self.cover_items=[]
        self.remove_other_annotations(page)
        self.clear_text_highlight();self.clear_selection()
        self.owner.page=page;self.pix=self.frames[page]
        self.redraw_ink();self.redraw_marks()
        if old in self.pictures:self.redraw_other_annotations(old)
        self.owner.update_controls()
        self.owner.schedule_persist()
        self.owner.status_label.setText(f"{page+1} / {len(self.frames)}페이지 · 연속 스크롤"+self.owner.draft_status_suffix())

    def scroll_to_page(self,page):
        if not self.continuous:return
        self.layout_busy=True
        try:
            rect=self.frames[page].sceneBoundingRect()
            self.centerOn(rect.center().x(),rect.top()+self.viewport().height()/(2*max(.001,self.transform().m11())))
        finally:self.layout_busy=False
        self.schedule_continuous()

    def scroll_changed(self,*_):
        if self.continuous and not self.layout_busy:
            self.track_scroll=True;self.schedule_continuous()

    def schedule_continuous(self):
        if self.continuous and not self.layout_busy and not self.render_timer.isActive():
            self.render_timer.start(25)

    def set_page_picture(self,page,image,quality):
        if page in self.pictures:
            self.scene_obj.removeItem(self.pictures.pop(page)[0])
        frame=self.frames[page]
        pic=QGraphicsPixmapItem(QPixmap.fromImage(image),frame)
        b=frame.boundingRect()
        pic.setTransform(QTransform.fromScale(b.width()/image.width(),b.height()/image.height()))
        pic.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        pic.setZValue(-1);pic.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.pictures[page]=(pic,quality)

    def remove_other_annotations(self,page):
        for it in self.other_annotations.pop(page,[]):self.scene_obj.removeItem(it)

    def redraw_other_annotations(self,page):
        self.remove_other_annotations(page)
        if page==self.owner.page or page not in self.pictures:return
        frame=self.frames[page]
        b=frame.boundingRect();pos=frame.pos()
        items=[]
        for stroke in self.owner.ink.get(str(page),[]):
            items.append(self.draw_stroke_item(stroke,frame=frame))
        for mark in self.owner.saved_masks.get(str(page),[]):
            items.extend(self.draw_mask_items(mark,True,frame,page))
        for mark in self.owner.draft_marks(page):
            items.extend(self.draw_mask_items(mark,False,frame,page))
        for idx,cover in enumerate(self.owner.reader_covers.get(str(page),[])):
            it=self.draw_cover_item(cover,frame,page,idx)
            if it is not None:items.append(it)
        self.other_annotations[page]=items

    def refresh_continuous(self):
        if not self.continuous or self.layout_busy or not self.owner.backend or not self.isVisible():return
        if self.owner.loading:
            self.schedule_continuous();return
        if self.track_scroll:
            self.track_scroll=False
            if (self.mode in ("pan","hand","underline") and self.selection is None and self.start is None
                    and self.hand_drag is None and self.middle_start is None):
                self.activate_page(self.center_page())
        vr=self.mapToScene(self.viewport().rect()).boundingRect()
        a=max(0,bisect.bisect_right(self.tops,vr.top())-1)
        b=min(len(self.frames)-1,bisect.bisect_right(self.tops,vr.bottom())-1)
        center=self.center_page()
        visible=sorted(range(a,b+1),key=lambda p:abs(p-center))
        # Bound live raster memory even at extreme zoom-out; keep the nearest
        # visible pages first. Render one page per event-loop turn.
        wanted=(visible+[p for p in (a-1,b+1) if 0<=p<len(self.frames)])[:10]
        wanted=set(wanted)
        for p in list(self.pictures):
            if p not in wanted:
                self.remove_other_annotations(p)
                self.scene_obj.removeItem(self.pictures.pop(p)[0])
        dpr=self.devicePixelRatioF()
        quality=max(800,min(MAX_DIM,int(math.ceil(MAX_DIM*self.transform().m11()*dpr*1.3/200)*200)))
        # Active high resolution is retained when present; off-screen neighbors
        # are rasterized at their actual display resolution, not card resolution.
        for p in sorted(wanted,key=lambda p:(p not in visible,abs(p-center))):
            if (p,quality) in self.render_failed:continue
            current=self.pictures.get(p)
            if current and current[1]>=quality:continue
            try:
                raw=self.owner.backend.render(p,quality)
                image=self.owner.as_image(raw,quiet=True)
                self.set_page_picture(p,image,quality)
                self.redraw_other_annotations(p)
            except Exception:
                self.render_failed.add((p,quality));self.owner.log(f"연속 스크롤 페이지 {p+1} 렌더 오류:\n"+traceback.format_exc())
                self.owner.status_label.setText(f"{p+1}페이지 표시 실패 · 진단 로그 확인")
            self.schedule_continuous()
            break

    def clear_text_highlight(self):
        if self.text_item is not None:
            self.scene_obj.removeItem(self.text_item);self.text_item=None

    def redraw_text_highlight(self):
        self.clear_text_highlight()
        if self.pix and self.mode=="text" and self.owner.text_page==self.owner.page and self.owner.text_rect:
            rect=self.scene_rect(self.owner.text_rect)
            pen=QPen(QColor("#2077c8"));pen.setCosmetic(True);pen.setWidthF(1.5)
            brush=QColor("#389df2");brush.setAlpha(65)
            self.text_item=self.scene_obj.addRect(rect,pen,QBrush(brush));self.text_item.setZValue(12)

    def fit(self,mode="page"):
        self.fit_mode=mode
        if not self.pix: return
        if self.continuous:
            self.layout_busy=True
            try:
                rect=self.pix.sceneBoundingRect()
                viewport=self.viewport().size()
                f=max(.001,(viewport.width()-24)/max(1,rect.width()))
                if mode=="page":f=min(f,max(.001,(viewport.height()-18)/max(1,rect.height())))
                self.resetTransform();self.scale(f,f)
            finally:self.layout_busy=False
            self.scroll_to_page(self.owner.page)
            self.owner.zoom_label.setText(f"{self.transform().m11()*100:.0f}%")
            return
        self.resetTransform()
        if mode=="page":
            self.fitInView(self.pix,Qt.AspectRatioMode.KeepAspectRatio)
        else:
            width=max(1,self.viewport().width()-24)
            f=width/self.pix.boundingRect().width()
            self.scale(f,f)
            self.centerOn(self.pix.boundingRect().center())
            self.verticalScrollBar().setValue(self.verticalScrollBar().minimum())

        self.owner.zoom_label.setText(f"{self.transform().m11()*100:.0f}%")

    def zoom(self,factor,anchor=None):
        if not self.pix or not math.isfinite(factor) or factor<=0:return
        old=self.transform().m11()
        new=max(.04,min(12,old*factor));factor=new/old
        if abs(factor-1)<.00001:return
        self.fit_mode=None
        if anchor is None:anchor=self.viewport().rect().center()
        before=self.mapToScene(anchor)
        old_anchor=self.transformationAnchor()
        self.layout_busy=True
        try:
            self.setTransformationAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
            self.scale(factor,factor)
            after=self.mapFromScene(before)
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value()+after.x()-anchor.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value()+after.y()-anchor.y())
        finally:
            self.setTransformationAnchor(old_anchor);self.layout_busy=False
        self.schedule_continuous()
        self.owner.zoom_label.setText(f"{self.transform().m11()*100:.0f}%")

    def handle_gesture(self,e):
        if e.type()==QEvent.Type.NativeGesture and e.gestureType()==Qt.NativeGestureType.ZoomNativeGesture:
            self.zoom(max(.05,1.0+e.value()),e.position().toPoint() if hasattr(e,"position") else e.localPos().toPoint());e.accept();return True
        if e.type()==QEvent.Type.Gesture:
            pinch=e.gesture(Qt.GestureType.PinchGesture)
            if pinch is not None:
                last=pinch.lastScaleFactor()
                factor=pinch.scaleFactor()/last if last>0 else pinch.scaleFactor()
                self.zoom(factor,pinch.centerPoint().toPoint())
                e.accept(pinch);return True
        return False

    def event(self,e):
        if hasattr(self,"pix") and self.handle_gesture(e):return True
        return super().event(e)

    def viewportEvent(self,e):
        if hasattr(self,"pix") and self.handle_gesture(e):return True
        return super().viewportEvent(e)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if getattr(self,"fit_mode",None) and getattr(self,"pix",None):
            self.fit(self.fit_mode)

    def remove_preview(self):
        if self.preview is not None:
            self.scene_obj.removeItem(self.preview)
            self.preview=None
        for extra in self.extra_previews:self.scene_obj.removeItem(extra)
        self.extra_previews=[]

    def mask_rects(self,start,end):
        """Split one underline drag at page boundaries, with no mask on the gap."""
        if not self.continuous:
            r=self.get_rect(start,end)
            return [(self.owner.page,r)] if r else []
        first=self.page_at(start)
        if first is None:return []
        frame=self.frames[first]
        if frame.sceneBoundingRect().contains(end):
            r=self.get_rect(start,end)
            return [(first,r)] if r else []
        lo,hi=sorted((start.y(),end.y()))
        a=max(0,bisect.bisect_right(self.tops,lo)-1)
        b=min(len(self.frames)-1,bisect.bisect_right(self.tops,hi)-1)
        result=[]
        for page in range(a,b+1):
            frame=self.frames[page];box=frame.boundingRect()
            # Skip gaps and pages not actually crossed by the drag.
            if min(hi,frame.sceneBoundingRect().bottom())<=max(lo,frame.sceneBoundingRect().top()):continue
            p,q=frame.mapFromScene(start),frame.mapFromScene(end)
            r=rect_normalize(p.x(),p.y(),q.x(),q.y(),box.width(),box.height(),minimum=3)
            if r:result.append((page,r))
        return result

    def get_rect(self,start,end):
        if not self.pix: return None
        sz=self.pix.boundingRect()
        h=0 if self.mode in ("crop","cover","text","pan") else 0.02*sz.height()
        start=self.pix.mapFromScene(start);end=self.pix.mapFromScene(end)
        if self.mode=="pan" and abs(start.y()-end.y())*self.transform().m11()<3:
            h=max(3,.014*sz.height())
        return rect_normalize(start.x(),start.y(),end.x(),end.y(),sz.width(),sz.height(),
                              line_height=h,minimum=8 if self.mode=="crop" else 3)

    def scene_rect(self,r,frame=None):
        frame=frame if frame is not None else self.pix
        b=frame.boundingRect(); x,y,w,h=r
        return frame.mapRectToScene(QRectF(x*b.width(),y*b.height(),w*b.width(),h*b.height()))

    def mask_key(self,mark,saved,page):
        coords,tape=mark_parts(mark)
        return (page,saved,tape,tuple(round(x,8) for x in coords))

    def annotation_at(self,point):
        page=self.page_at(point)
        if page is None:return None
        o=self.owner
        frame=self.frames[page] if self.continuous else self.pix
        covers=o.page_cover_entries() if page==o.page else list(enumerate(o.reader_covers.get(str(page),[])))
        for idx,cover in reversed(covers):
            if self.scene_rect(cover["rect"],frame).contains(point):return ("cover",page,idx)
        saved=o.page_saved_masks() if page==o.page else o.saved_masks.get(str(page),[])
        draft=o.draft_marks(page)
        candidates=[(False,m) for m in reversed(draft)]+[(True,m) for m in reversed(saved)]
        candidates.sort(key=lambda pair:mark_parts(pair[1])[1]!="white")
        for is_saved,mark in candidates:
            if self.scene_rect(mark_parts(mark)[0],frame).contains(point):
                return ("mask",page,self.mask_key(mark,is_saved,page))
        return None

    def toggle_annotation(self,hit):
        if not hit:return False
        kind,page,key=hit
        if kind=="cover":self.owner.toggle_cover(key,page)
        else:
            toggles=self.owner.mask_click_overrides
            self.owner.remember_undo("mask_click","마스크 공개/재가리기",(key,key in toggles),page)
            if key in toggles:toggles.remove(key)
            else:toggles.add(key)
            self.redraw_marks();self.owner.update_controls()
        return True

    def clear_selection(self):
        if self.selection_item is not None:
            self.scene_obj.removeItem(self.selection_item)
            self.selection_item=None
        self.selection=None
        self.owner.selected_text="";self.owner.text_rect=None;self.owner.text_page=None
        if hasattr(self.owner,"text_btn"):self.owner.text_btn.setEnabled(False)

    def set_selection(self,rect):
        self.clear_selection()
        self.selection=(self.owner.page,rect)
        pen=QPen(QColor("#267bd0"));pen.setCosmetic(True);pen.setStyle(Qt.PenStyle.DashLine);pen.setWidthF(1.5)
        self.selection_item=self.scene_obj.addRect(self.scene_rect(rect),pen,QBrush(QColor(40,128,230,35)))
        self.selection_item.setZValue(14)
        self.owner.text_btn.setEnabled(not self.owner.loading)
        self.owner.status("영역 선택 · ⌘C/Ctrl+C 글자 복사 · 우클릭 북마크로 마스크/가림막 적용")

    def draw_mask_items(self,mark,saved,frame=None,page=None):
        items=[]
        coords,key=mark_parts(mark)
        rect=self.scene_rect(coords,frame)
        _,base,_,_=TAPES[key]
        revealed=self.owner.reveal_all_masks.isChecked() ^ (self.mask_key(mark,saved,self.owner.page if page is None else page) in self.owner.mask_click_overrides)
        if key=="white":
            if not revealed:
                fill=self.scene_obj.addRect(rect,QPen(Qt.PenStyle.NoPen),QBrush(QColor("#ffffff")))
                fill.setZValue(8);items.append(fill)
            return items
        pen=QPen(QColor("#126aa4" if saved else "#db342d"));pen.setCosmetic(True);pen.setWidthF(2)
        if saved:pen.setStyle(Qt.PenStyle.DashLine)
        z=2 if saved else 4
        if not revealed:
            fill=self.scene_obj.addRect(rect,QPen(Qt.PenStyle.NoPen),QBrush(QColor(base)))
            fill.setZValue(z);items.append(fill)
            pattern=tape_pattern(key)
            if pattern is not None:
                item=self.scene_obj.addRect(rect,QPen(Qt.PenStyle.NoPen),pattern)
                item.setZValue(z+.1);items.append(item)
        outline=self.scene_obj.addRect(rect,pen,QBrush(Qt.BrushStyle.NoBrush))
        outline.setZValue(z+.2);items.append(outline)
        return items

    def draw_cover_item(self,cover,frame=None,page=None,index=None):
        page=self.owner.page if page is None else page
        opened=(bool(cover.get("revealed")) or self.owner.covers_revealed) ^ ((page,index) in self.owner.cover_click_overrides)
        if opened:return None
        it=self.scene_obj.addRect(self.scene_rect(cover["rect"],frame),QPen(Qt.PenStyle.NoPen),QBrush(QColor("#ffffff")))
        it.setZValue(10)
        return it

    def redraw_covers(self):
        for it in self.cover_items:self.scene_obj.removeItem(it)
        self.cover_items=[]
        if self.pix:
            for idx,cover in self.owner.page_cover_entries():
                it=self.draw_cover_item(cover,index=idx)
                if it is not None:self.cover_items.append(it)

    def cover_at(self,point):
        for index,cover in reversed(self.owner.page_cover_entries()):
            if self.scene_rect(cover["rect"]).contains(point):return index
        return None

    def redraw_marks(self):
        for it in self.overlays:
            self.scene_obj.removeItem(it)
        self.overlays=[]
        if not self.pix: return
        if hasattr(self.owner,"draw_excerpt_regions"):
            self.overlays.extend(self.owner.draw_excerpt_regions())
        if self.mode=="crop": return
        for saved,marks in ((True,self.owner.page_saved_masks()),(False,self.owner.marks)):
            for mark in marks:self.overlays.extend(self.draw_mask_items(mark,saved))
        self.redraw_covers();self.redraw_text_highlight()
        if self.continuous:
            for page in list(self.pictures):
                if page!=self.owner.page:self.redraw_other_annotations(page)

    def reset_pen_gesture(self):
        self.pen_points=None;self.erasing=False;self.erase_recorded=False
        if self.pen_preview is not None:
            self.scene_obj.removeItem(self.pen_preview);self.pen_preview=None

    def page_point(self,point):
        point=self.pix.mapFromScene(point)
        if self.continuous:
            rect=self.pix.boundingRect()
            return [max(0,min(1,point.x()/rect.width())),max(0,min(1,point.y()/rect.height()))]
        original=self.owner.original
        a,b,c,d=crop_pixels(self.owner.crop,original.width(),original.height())
        return [max(0,min(1,(a+max(0,min(c,point.x())))/original.width())),
                max(0,min(1,(b+max(0,min(d,point.y())))/original.height()))]

    def stroke_geometry(self,stroke,frame=None):
        o=self.owner
        if self.continuous:
            b=(frame if frame is not None else self.pix).boundingRect()
            return stroke_pixels(stroke,None,round(b.width()),round(b.height()))
        return stroke_pixels(stroke,o.crop,o.original.width(),o.original.height())

    def stroke_path(self,stroke,frame=None):
        points,thickness=self.stroke_geometry(stroke,frame)
        path=QPainterPath(QPointF(*points[0]))
        for x,y in points[1:]:path.lineTo(x,y)
        if len(points)==1:path.lineTo(points[0][0]+.001,points[0][1])
        pen=QPen(QColor(PEN_COLORS[stroke["color"]]))
        pen.setWidthF(thickness)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap);pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        return path,pen

    def draw_stroke_item(self,stroke,frame=None):
        frame=frame if frame is not None else self.pix
        path,pen=self.stroke_path(stroke,frame)
        item=QGraphicsPathItem(path,frame);item.setPen(pen);item.setZValue(1)
        return item

    def redraw_ink(self):
        for item in self.ink_items:self.scene_obj.removeItem(item)
        self.ink_items=[]
        if self.pix:
            for stroke in self.owner.page_ink():self.ink_items.append(self.draw_stroke_item(stroke))

    def add_pen_point(self,point):
        p=self.page_point(point)
        if self.pen_points is not None and len(self.pen_points)<12000 and (not self.pen_points or self.pen_points[-1]!=p):
            self.pen_points.append(p)

    def current_pen_stroke(self):
        o=self.owner
        return make_stroke(self.pen_points,o.pen_color.currentData(),o.pen_width.value()/1000)

    def erase_at(self,point):
        if not self.pix:return
        o=self.owner
        tolerance=7/max(.01,self.transform().m11())
        point=self.pix.mapFromScene(point)
        for i,stroke in reversed(list(enumerate(o.page_ink()))):
            pts,width=self.stroke_geometry(stroke)
            if stroke_hit(pts,point.x(),point.y(),tolerance+width/2):
                o.erase_ink(i);return

    def saved_mask_at(self,point):
        if not self.pix:return None
        # Match the topmost saved rectangle in displayed coordinates, but
        # retain the original full-page list index even when cropped.
        entries=list(reversed(self.owner.page_saved_entries()))
        # White exclusions are always on top, even over newer ordinary masks.
        entries.sort(key=lambda pair:mark_parts(pair[1])[1]!="white")
        for index,mark in entries:
            rect=self.scene_rect(mark_parts(mark)[0])
            if rect.contains(point):return index
        return None

    def move_hand(self,point):
        origin,last,hit,moved=self.hand_drag
        if not moved and (point-origin).manhattanLength()<QApplication.startDragDistance():
            return
        delta=point-last
        self.hand_drag=(origin,point,hit,True)
        self.horizontalScrollBar().setValue(self.horizontalScrollBar().value()-delta.x())
        self.verticalScrollBar().setValue(self.verticalScrollBar().value()-delta.y())

    def mousePressEvent(self,e):
        if self.pix and self.mode=="hand" and e.button()==Qt.MouseButton.LeftButton:
            point=mouse_point(e)
            self.hand_drag=(point,point,self.annotation_at(self.mapToScene(point)),False)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            e.accept();return
        if self.pix and e.button()==Qt.MouseButton.MiddleButton:
            self.middle_start=mouse_point(e);e.accept();return
        if self.pix and self.mode=="pan" and e.button()==Qt.MouseButton.LeftButton:
            point=self.mapToScene(mouse_point(e))
            self.pan_start=(mouse_point(e),self.annotation_at(point))
            if self.select_at(point,notify=False):
                self.clear_selection()
                self.start=point
            e.accept();return
        if self.pix and self.mode!="pan" and e.button()==Qt.MouseButton.LeftButton:
            if not self.select_at(self.mapToScene(mouse_point(e))):
                e.accept();return
        if self.pix and self.mode in ("pen","erase") and e.button()==Qt.MouseButton.LeftButton:
            point=self.mapToScene(mouse_point(e))
            if self.pix.sceneBoundingRect().contains(point):
                if self.mode=="pen":
                    self.reset_pen_gesture();self.pen_points=[];self.add_pen_point(point)
                    self.pen_preview=self.draw_stroke_item(self.current_pen_stroke())
                else:
                    self.erasing=True;self.erase_recorded=False;self.erase_at(point)
            e.accept();return
        if self.pix and self.mode=="delete" and e.button()==Qt.MouseButton.LeftButton:
            index=self.saved_mask_at(self.mapToScene(mouse_point(e)))
            if index is not None:self.owner.delete_saved_mask(index)
            else:self.owner.status("삭제할 저장 마스크를 클릭하세요. 흰색 마스크도 클릭하여 삭제할 수 있습니다.")
            e.accept();return
        if self.pix and self.mode in ("underline","crop","cover","text") and e.button()==Qt.MouseButton.LeftButton:
            p=self.mapToScene(mouse_point(e))
            if self.pix.sceneBoundingRect().contains(p):
                self.start=p; self.remove_preview(); e.accept(); return
        super().mousePressEvent(e)

    def mouseMoveEvent(self,e):
        if self.hand_drag is not None:
            self.move_hand(mouse_point(e));e.accept();return
        if self.middle_start is not None:
            point=mouse_point(e);delta=point-self.middle_start;self.middle_start=point
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value()-delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value()-delta.y())
            e.accept();return
        if self.pen_points is not None:
            self.add_pen_point(self.mapToScene(mouse_point(e)))
            path,pen=self.stroke_path(self.current_pen_stroke())
            self.pen_preview.setPath(path);self.pen_preview.setPen(pen)
            e.accept();return
        if self.erasing:
            self.erase_at(self.mapToScene(mouse_point(e)));e.accept();return
        if self.start is not None:
            p=self.mapToScene(mouse_point(e))
            self.remove_preview()
            if self.mode=="underline" and self.continuous:
                for page,r in self.mask_rects(self.start,p):
                    key=self.owner.selected_tape()
                    pen=QPen(Qt.PenStyle.NoPen) if key=="white" else QPen(QColor("#e94637"))
                    pen.setCosmetic(True);pen.setWidthF(2)
                    fill=QColor(TAPES[key][1])
                    if key!="white":fill.setAlpha(100)
                    item=self.scene_obj.addRect(self.scene_rect(r,self.frames[page]),pen,QBrush(fill))
                    item.setZValue(9 if key=="white" else 7);self.extra_previews.append(item)
                e.accept();return
            r=self.get_rect(self.start,p)
            if r:
                pen=QPen(QColor("#00a8ff" if self.mode=="crop" else "#e94637")); pen.setWidthF(2); pen.setCosmetic(True)
                fill=QColor("#00a8ff" if self.mode=="crop" else TAPES[self.owner.selected_tape()][1]); fill.setAlpha(100)
                if self.mode in ("text","pan"):
                    pen=QPen(QColor("#2077c8"));pen.setCosmetic(True);pen.setWidthF(1.5)
                    fill=QColor("#389df2");fill.setAlpha(65)
                elif self.mode=="cover" or self.mode=="underline" and self.owner.selected_tape()=="white":
                    pen=QPen(Qt.PenStyle.NoPen);fill=QColor("#ffffff")
                self.preview=self.scene_obj.addRect(self.scene_rect(r),pen,QBrush(fill))
                self.preview.setZValue(14 if self.mode=="pan" else 12 if self.mode=="text" else 11 if self.mode=="cover" else 9 if self.owner.selected_tape()=="white" and self.mode=="underline" else 7)
            e.accept(); return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self,e):
        if self.hand_drag is not None and e.button()==Qt.MouseButton.LeftButton:
            self.move_hand(mouse_point(e))
            _,_,hit,moved=self.hand_drag
            self.hand_drag=None;self.setCursor(Qt.CursorShape.OpenHandCursor)
            if not moved:self.toggle_annotation(hit)
            e.accept();return
        if e.button()==Qt.MouseButton.MiddleButton and self.middle_start is not None:
            self.middle_start=None;e.accept();return
        if e.button()==Qt.MouseButton.LeftButton and self.pan_start is not None:
            start,hit=self.pan_start;self.pan_start=None
            point=self.mapToScene(mouse_point(e))
            rect=self.get_rect(self.start,point) if self.start is not None else None
            self.start=None;self.remove_preview()
            if (mouse_point(e)-start).manhattanLength()<QApplication.startDragDistance():
                self.toggle_annotation(hit)
            elif rect:self.set_selection(rect)
            e.accept();return
        if e.button()==Qt.MouseButton.LeftButton and self.pen_points is not None:
            self.add_pen_point(self.mapToScene(mouse_point(e)))
            stroke=self.current_pen_stroke();self.reset_pen_gesture();self.owner.add_ink(stroke)
            e.accept();return
        if e.button()==Qt.MouseButton.LeftButton and self.erasing:
            self.erasing=False;self.erase_recorded=False;e.accept();return
        if self.start is not None and e.button()==Qt.MouseButton.LeftButton:
            p=self.mapToScene(mouse_point(e)); r=self.get_rect(self.start,p)
            mask_parts=self.mask_rects(self.start,p) if self.mode=="underline" and self.continuous else None
            short=(mouse_point(e)-self.mapFromScene(self.start)).manhattanLength()<QApplication.startDragDistance()
            hit=self.annotation_at(p) if short and self.mode in ("underline","cover") else None
            self.start=None; self.remove_preview()
            if hit:self.toggle_annotation(hit);e.accept();return
            if short and self.mode in ("underline","cover"):e.accept();return
            if mask_parts is not None:
                self.owner.add_marks_across_pages(mask_parts)
                e.accept();return
            if r:
                if self.mode=="crop": self.owner.apply_crop(r)
                elif self.mode=="cover":self.owner.add_cover(r)
                elif self.mode=="text":self.owner.select_text(r)
                else: self.owner.add_mark(r)
            elif self.mode=="cover":
                idx=self.cover_at(p)
                if idx is not None:self.owner.toggle_cover(idx)
            e.accept(); return
        super().mouseReleaseEvent(e)

    def build_context_menu(self,point=None,card_last=False):
        o=self.owner
        if point is not None and self.continuous:self.select_at(point,notify=False)
        menu=QMenu(self)
        editing=self.mode=="underline" or bool(o.draft_count()) and self.mode in ("pan","hand")
        def item(label,fn,enabled=True,group=None):
            a=(menu if group is None else group).addAction(label); a.setEnabled(enabled)
            a.triggered.connect(lambda checked=False:fn())
            return a
        ready=bool(o.backend is not None and not o.loading)
        card_item=item("카드 저장 (Enter)" if editing or o.draft_count() else "카드 추가 (Enter)",o.context_card_action,ready and (not editing or bool(o.draft_count())))
        if hasattr(o,"excerpt_menu_state"):
            label,enabled=o.excerpt_menu_state();card_item.setText(label);card_item.setEnabled(enabled)
        if o.draft_count() and not hasattr(o,"excerpt_menu_state"):
            card_item.setText(card_item.text()+f" · {page_label(o.draft_page_ids())}페이지")
        card_item.setObjectName("pucCardAction")
        for i,key in enumerate(o.bookmarks,1):
            if key in BOOKMARK_ACTIONS:
                label=BOOKMARK_ACTIONS[key][0]
                act=item(f"{i}. {label}",lambda k=key:o.apply_bookmark(k),ready or key in ("minimize","full"))
            else:act=item(f"{i}. 미지정",o.edit_bookmarks)
            act.setObjectName(f"pucBookmark{i}")
        item("선택한 글자 복사 (⌘C)" if sys.platform=="darwin" else "선택한 글자 복사 (Ctrl+C)",o.copy_selection,ready and o.has_text_selection())
        item("북마크 1–10 설정…",o.edit_bookmarks)
        item("영역 선택 (R)",o.selection_mode,ready)
        hand=item("손바닥 (H)",o.hand_mode,ready)
        hand.setCheckable(True);hand.setChecked(self.mode=="hand")
        hit=self.annotation_at(point) if point is not None else None
        if hit:item("이 마스크 / 가림막 공개 · 다시 가리기",lambda h=hit:self.toggle_annotation(h),ready)
        if hit and hit[0]=="mask" and not hit[2][1] and hasattr(o,"delete_excerpt_mask"):
            item("이 발췌 마스크 삭제",lambda k=hit[2]:o.delete_excerpt_mask(k),ready)
        base_menu=menu;menu=base_menu.addMenu("기타 기능")
        item("덱 목록 새로고침",o.refresh_decks,not o.loading)
        item("현재 작업 되돌리기 (⌘Z)",o.undo_current_tool,ready and o.can_undo())
        item("카드 작성 취소 (Esc)",o.cancel_card,ready and editing)
        if ready:
            tapes=menu.addMenu("마스킹 테이프")
            for key,(label,_,_,_) in TAPES.items():
                a=tapes.addAction(tape_icon(key),label)
                a.setCheckable(True); a.setChecked(o.selected_tape()==key)
                a.triggered.connect(lambda checked=False,k=key:o.apply_bookmark("mask:"+k))
        menu.addSeparator()
        pen=menu.addMenu("펜 / 흰색 가림막")
        item("펜 모드 종료 (P)" if self.mode=="pen" else "펜 사용 (P)",o.toggle_pen_mode,ready,pen)
        item("펜 지우개 (E)",o.toggle_eraser_mode,ready,pen)
        item("흰색 가림막 (W) · 리더 전용",lambda:o.apply_bookmark("cover"),ready,pen)
        cover=self.cover_at(point) if point is not None and ready else None
        if cover is not None:
            item("이 흰색 가림막 공개 / 다시 가리기",lambda:o.toggle_cover(cover),ready)
            item("이 흰색 가림막 삭제",lambda:o.delete_cover(cover),ready,pen)
        item("흰색 가림막 전체 공개 / 다시 가리기 (Shift+W)",o.toggle_covers_revealed,ready,pen)
        item("현재 작업 되돌리기 (⌘Z)",o.undo_current_tool,ready and o.can_undo(),pen)
        item("현재 페이지 펜 전체 삭제…",o.clear_ink,ready and bool(o.page_ink()),pen)
        text_menu=menu.addMenu("글자 읽기 / 복사")
        item("현재 페이지 전체 글자 복사",o.copy_page_text,ready,text_menu)
        menu.addSeparator()
        index=self.saved_mask_at(point) if point is not None else None
        item("이 저장 마스크 삭제",lambda:o.delete_saved_mask(index),ready and index is not None)
        action=menu.addAction("저장 마스크 삭제 모드 (D)")
        action.setCheckable(True);action.setChecked(self.mode=="delete")
        action.setEnabled(ready and (bool(o.page_saved_masks()) or self.mode=="delete"))
        action.triggered.connect(lambda _:o.toggle_delete_mode())
        undo_hint="⌘⌥Z" if sys.platform=="darwin" else "Ctrl+Alt+Z"
        item("저장 마스크 삭제 되돌리기 ("+undo_hint+")",o.undo_saved_delete,ready and o.can_undo_saved_delete())
        item("현재 페이지 저장 마스크 모두 삭제…",o.clear_saved_page,ready and bool(o.saved_masks.get(str(o.page))))
        reveal=menu.addAction("모든 마스크 공개 (V)")
        reveal.setCheckable(True)
        reveal.setChecked(o.reveal_all_masks.isChecked())
        reveal.setEnabled(ready)
        reveal.toggled.connect(o.reveal_all_masks.setChecked)
        menu.addSeparator()
        scroll=menu.addAction("연속 스크롤 (C)");scroll.setCheckable(True);scroll.setChecked(o.continuous_scroll.isChecked());scroll.toggled.connect(o.continuous_scroll.setChecked)
        navigation=menu.addMenu("페이지 이동")
        item("이전 페이지 (←)",lambda:o.change_page(o.page-1),ready and o.page>0,navigation)
        item("다음 페이지 (→)",lambda:o.change_page(o.page+1),ready and o.page<o.backend.count-1,navigation)
        menu.addSeparator()
        item("단축키 목록 / 도움말",o.shortcut_help)
        item("리더 최소화 (⌘M)" if sys.platform=="darwin" else "리더 최소화 (Ctrl+M)",o.minimize_reader)
        return base_menu

    def anchored_context_menu(self,point,pos):
        menu=self.build_context_menu(point)
        card=next(a for a in menu.actions() if a.objectName()=="pucCardAction")
        height=max(1,menu.actionGeometry(card).height())
        # Qt aligns the supplied action to the popup point. Offset it so the
        # centre of the action is directly beside the cursor.
        return menu,card,pos+QPoint(4,-height//2)

    def contextMenuEvent(self,e):
        menu,card,pos=self.anchored_context_menu(self.mapToScene(e.pos()),e.globalPos())
        menu.exec(pos,card)
        menu.deleteLater()
        e.accept()

    def wheelEvent(self,e):
        if e.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier):
            angle=e.angleDelta().y()
            delta=angle/120 if angle else e.pixelDelta().y()/80
            if delta:self.zoom(math.exp(max(-6,min(6,delta))*math.log(1.15)),mouse_point(e))
            e.accept()
        else:super().wheelEvent(e)

class ReaderWindow(QMainWindow):
    def __init__(self,mw):
        super().__init__(mw,Qt.WindowType.Window)
        self.setWindowFlag(Qt.WindowType.WindowMinimizeButtonHint,True)
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint,True)
        self.setWindowFlag(Qt.WindowType.WindowCloseButtonHint,True)
        self.mw=mw
        self.profile=Path(mw.pm.profileFolder())
        self.data_dir=self.profile/"pdf_underline_cards"
        self.data_dir.mkdir(parents=True,exist_ok=True)
        self.state_path=self.data_dir/"state.json"
        self.logger=logging.getLogger("pdf_underline_cards."+str(self.profile))
        self.logger.setLevel(logging.INFO); self.logger.propagate=False
        if not self.logger.handlers:
            h=RotatingFileHandler(self.data_dir/"diagnostics.log",maxBytes=1_000_000,backupCount=2,encoding="utf-8")
            h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
            self.logger.addHandler(h)
        self.path=None; self.html_revision=None; self.backend=None; self.page=0; self.original=None; self.image=None
        self.image_page=None;self.document_sizes=None
        self.reader_covers={};self.covers_revealed=False
        self.mask_click_overrides=set();self.cover_click_overrides=set();self.bookmarks=list(DEFAULT_BOOKMARKS)
        self.selected_text="";self.text_rect=None;self.text_page=None;self.text_return_mode="pan"
        self.crop=None; self._draft_pages={}; self.marks=[]; self.saved_masks={}; self.saved_count=0; self.loading=False
        self.state={"recent":[],"docs":{}}
        self.undo_history=[];self.undoing=False
        self._decks_loaded=False
        self.delete_return_mode="pan"
        self.pen_return_mode="pan";self.ink={}
        self.setWindowTitle("PDF 밑줄 카드 | "+VERSION)
        self.resize(1320,850)
        self.setMinimumSize(720,460)
        self.setAcceptDrops(True)
        self.shortcuts=[]
        self.make_ui()
        try:
            self.state=load_state(self.state_path)
        except Exception:
            self.log("상태 불러오기 실패:\n"+traceback.format_exc())
            self.state_path=self.data_dir/"state_recovered.json"
            self.status("기존 상태 파일 오류: 원본 보존, 새 상태 파일 사용")
        raw=self.state.get("bookmarks",DEFAULT_BOOKMARKS)
        if isinstance(raw,list):self.bookmarks=["copy" if x=="text" else x if isinstance(x,str) and x in BOOKMARK_ACTIONS else "" for x in (raw+[""]*10)[:10]]
        self.continuous_scroll.blockSignals(True)
        self.continuous_scroll.setChecked(bool(self.state.get("continuous_scroll",True)))
        self.continuous_scroll.blockSignals(False)
        self.log(f"시작 v{VERSION} | Python {sys.version.split()[0]} | {platform.platform()} | {self.profile}")
        self.refresh_recent()
        self.refresh_decks()
        self.update_controls()

    @property
    def marks(self):
        return self._draft_pages.setdefault(self.page,[])

    @marks.setter
    def marks(self,values):
        self._draft_pages[self.page]=list(values)

    def draft_marks(self,page):
        return self._draft_pages.get(page,[])

    def draft_page_ids(self):
        return sorted(p for p,marks in self._draft_pages.items() if marks)

    def draft_count(self):
        return sum(len(marks) for marks in self._draft_pages.values())

    def draft_status_suffix(self):
        return f" · 작성 {self.draft_count()}개 / {page_label(self.draft_page_ids())}페이지" if self.draft_count() else ""

    def log(self,s):
        self.logger.info(str(s))
        if hasattr(self,"diag"):
            self.diag.appendPlainText(str(s))

    def status(self,s):
        self.status_label.setText(str(s))
        self.log(s)

    def fail(self,label):
        msg=label+"\n"+traceback.format_exc()
        self.log(msg)
        self.status_label.setText(label)
        QMessageBox.warning(self,"PDF 밑줄 카드",msg)

    def button(self,label,fn,layout=None):
        b=QPushButton(label)
        b.clicked.connect(fn)
        # A QLayout is falsey while empty, even though it is valid.
        if layout is not None:
            layout.addWidget(b)
        return b

    def make_ui(self):
        central=QWidget(); self.setCentralWidget(central)
        root=QVBoxLayout(central); root.setContentsMargins(10,0,10,8)
        # The trigger is the only layout-managed element after a PDF opens.
        # The actual tool panel floats above the viewer, so hover never resizes
        # the viewport, resets fit-to-width, scrolls, or moves mask coordinates.
        self.top_slot=QWidget(central)
        self.top_slot.setFixedHeight(10)
        self.top_slot.setMouseTracking(True)
        self.top_slot.setToolTip("상단 도구창 · 마우스를 위쪽 가장자리로 이동")
        root.addWidget(self.top_slot)
        self.top_slot.installEventFilter(self)
        self.top_tools=QWidget(central)
        self.top_tools.setObjectName("pucTopTools")
        self.top_tools.setAutoFillBackground(True)
        top_layout=QVBoxLayout(self.top_tools)
        top_layout.setContentsMargins(10,8,10,8)
        self._toolbar_document=False
        self._toolbar_left_at=None
        toolbar=QHBoxLayout(); top_layout.addLayout(toolbar)
        open_hint = "⌘⌥O" if sys.platform=="darwin" else "Ctrl+Alt+O"
        self.open_btn=self.button("PDF / HTML 열기…  "+open_hint,self.choose_pdf,toolbar)
        self.open_btn.setMinimumHeight(32)
        self.open_btn.setStyleSheet("QPushButton{background:#1763b6;color:white;border-radius:6px;padding:5px 12px;} QPushButton:hover{background:#104e95;} QPushButton:disabled{background:#778595;}")
        self.open_btn.setToolTip("컴퓨터에서 PDF 또는 HTML 파일 선택  "+open_hint)
        self.recent=QComboBox(); self.recent.setMinimumWidth(130); self.recent.setMaximumWidth(270)
        toolbar.addWidget(self.recent)
        self.recent_btn=self.button("다시 열기",self.open_recent,toolbar)
        toolbar.addStretch(1)
        self.prev_btn=self.button("◀ 이전",lambda:self.change_page(self.page-1),toolbar)
        self.page_spin=QSpinBox(); self.page_spin.setMinimum(1); self.page_spin.setMaximum(1); self.page_spin.setKeyboardTracking(False)
        self.page_spin.valueChanged.connect(lambda n:self.change_page(n-1))
        toolbar.addWidget(self.page_spin)
        self.page_label=QLabel("/ 0"); toolbar.addWidget(self.page_label)
        self.next_btn=self.button("다음 ▶",lambda:self.change_page(self.page+1),toolbar)
        toolbar.addStretch(1)
        self.text_btn=self.button("복사 (⌘C)" if sys.platform=="darwin" else "복사 (Ctrl+C)",self.copy_selection,toolbar)
        self.text_btn.setToolTip("기본 읽기 모드에서 글자를 드래그한 뒤 복사합니다.")
        self.full_btn=self.button("전체 화면 (F11)",self.toggle_full,toolbar)

        tools=QHBoxLayout(); top_layout.addLayout(tools)
        self.crop_btn=self.button("문제 영역 지정",self.start_crop); self.crop_btn.hide()
        self.reset_crop_btn=self.button("페이지 전체",self.reset_crop); self.reset_crop_btn.hide()
        self.mark_btn=self.button("카드 추가",self.card_action,tools)
        self.pan_btn=self.button("취소",self.cancel_card,tools)
        self.tape_combo=QComboBox()
        self.tape_combo.setToolTip("마스킹 테이프 · 다음에 그릴 마스크의 색상/패턴 · 흰색은 테두리 없이 다른 마스크처럼 공개/재가림")
        self.tape_combo.setMinimumWidth(116)
        self.tape_combo.setMaximumWidth(152)
        for key,(label,_,_,_) in TAPES.items():
            self.tape_combo.addItem(tape_icon(key),label,key)
        self.tape_combo.setCurrentIndex(self.tape_combo.findData(DEFAULT_TAPE))
        self.tape_combo.activated.connect(self.tape_activated)
        tools.addWidget(self.tape_combo)
        tools.addStretch(1)
        self.fit_page_btn=self.button("페이지 맞춤",lambda:self.view.fit("page"),tools)
        self.fit_width_btn=self.button("너비 맞춤",lambda:self.view.fit("width"),tools)
        self.zoom_out=self.button("−",lambda:self.view.zoom(1/1.2),tools)
        self.zoom_in=self.button("+",lambda:self.view.zoom(1.2),tools)
        self.zoom_label=QLabel(""); tools.addWidget(self.zoom_label)

        self.pen_btn=self.button("펜 (P)",self.toggle_pen_mode,tools)
        self.pen_btn.setCheckable(True)
        self.pen_btn.setToolTip("P · 펜 모드 전환. 작성 중인 마스크는 유지됩니다.")
        self.pen_panel=QWidget(self.top_tools);pen_row=QHBoxLayout(self.pen_panel)
        pen_row.setContentsMargins(0,0,0,0);top_layout.addWidget(self.pen_panel)
        pen_row.addWidget(QLabel("펜 색상"))
        self.pen_color=QComboBox()
        names={"black":"검정","red":"빨강","blue":"파랑","green":"초록","purple":"보라","orange":"주황"}
        for key,color in PEN_COLORS.items():
            pix=QPixmap(24,14);pix.fill(QColor(color))
            self.pen_color.addItem(QIcon(pix),names[key],key)
        self.pen_color.setCurrentIndex(self.pen_color.findData(DEFAULT_PEN_COLOR))
        self.pen_color.currentIndexChanged.connect(self.pen_settings_changed)
        self.pen_color.activated.connect(lambda *_:self.view.setFocus())
        pen_row.addWidget(self.pen_color)
        pen_row.addWidget(QLabel("두께"))
        self.pen_width=QSpinBox();self.pen_width.setRange(1,15);self.pen_width.setValue(3)
        self.pen_width.setToolTip("페이지 짧은 변의 0.1% 단위")
        self.pen_width.valueChanged.connect(self.pen_settings_changed);pen_row.addWidget(self.pen_width)
        self.pen_width.editingFinished.connect(lambda:self.view.setFocus())
        self.eraser_btn=self.button("펜 지우개 (E)",self.toggle_eraser_mode,pen_row)
        self.eraser_btn.setCheckable(True)
        self.cover_btn=self.button("흰색 가림막 (W)",self.toggle_cover_mode,pen_row)
        self.cover_btn.setCheckable(True)
        self.cover_btn.setToolTip("PDF 리더 전용 · 드래그하여 흰색 사각형, 클릭하여 공개/재가림. 카드에는 포함되지 않음.")
        self.cover_reveal_btn=self.button("가림막 전체 공개 (Shift+W)",self.toggle_covers_revealed,pen_row)
        self.cover_reveal_btn.setCheckable(True)
        self.pen_undo_btn=self.button("현재 작업 되돌리기 (⌘Z)",self.undo_current_tool,pen_row)
        self.pen_clear_btn=self.button("펜 전체 삭제…",self.clear_ink,pen_row)
        pen_row.addStretch(1)
        self.pen_panel.hide()
        self.split=QSplitter(Qt.Orientation.Horizontal); root.addWidget(self.split,1)
        self.pages=QStackedWidget()
        self.split.addWidget(self.pages)
        self.welcome=QWidget()
        self.welcome.setObjectName("pucWelcome")
        self.welcome.setStyleSheet("#pucWelcome{background:#30363e;border-radius:8px;} #pucWelcome QLabel{color:#e1e9f1;}")
        empty=QVBoxLayout(self.welcome)
        empty.addStretch()
        caption=QLabel("이곳에 PDF 또는 HTML 파일을 끌어다 놓으세요")
        caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        caption.setWordWrap(True)
        caption.setStyleSheet("font-size:17px;padding:10px;")
        empty.addWidget(caption)
        self.pick_btn=self.button("PDF / HTML 파일 선택…",self.choose_pdf)
        self.pick_btn.setMinimumSize(160,40)
        self.pick_btn.setStyleSheet(self.open_btn.styleSheet())
        empty.addWidget(self.pick_btn,0,Qt.AlignmentFlag.AlignHCenter)
        empty.addStretch()
        self.pages.addWidget(self.welcome)
        self.view=PageView(self)
        self.pages.addWidget(self.view)
        panel=QWidget(); lay=QVBoxLayout(panel); lay.setContentsMargins(12,0,0,0)
        self.split.addWidget(panel); panel.hide(); panel.setMinimumWidth(0)
        self.split.setStretchFactor(0,4); self.split.setStretchFactor(1,1); self.split.setSizes([1320,0])
        title=QLabel("현재 카드"); f=QFont(title.font()); f.setBold(True); f.setPointSize(f.pointSize()+2); title.setFont(f); lay.addWidget(title)
        self.doc_label=QLabel("PDF를 불러오세요."); self.doc_label.setTextFormat(Qt.TextFormat.PlainText); self.doc_label.setWordWrap(True); lay.addWidget(self.doc_label)
        self.mode_label=QLabel("밑줄 모드"); self.mode_label.setWordWrap(True); lay.addWidget(self.mode_label)
        self.count_label=QLabel("밑줄 0개 · 저장 0장"); tools.addWidget(self.count_label)
        row=QHBoxLayout(); lay.addLayout(row)
        self.undo_btn=self.button("되돌리기 (⌘Z)",self.undo_current_tool,tools)
        self.clear_btn=self.button("작성 지우기",self.clear_marks,tools)
        row=QHBoxLayout(); lay.addLayout(row); row.addWidget(QLabel("가리기 높이 (%)"))
        self.mark_height=QSpinBox(); self.mark_height.setRange(1,15); self.mark_height.setValue(2); row.addWidget(self.mark_height)
        self.mask=QCheckBox("앞면에서 밑줄 영역 가리기"); self.mask.setChecked(True); self.mask.stateChanged.connect(self.mask_changed); lay.addWidget(self.mask)
        lay.addWidget(QLabel("저장할 덱"))
        self.deck=DeckComboBox(self.refresh_decks); self.deck.setToolTip("클릭하면 Anki의 최신 덱 목록을 불러옵니다."); self.deck.setMinimumWidth(160); self.deck.currentIndexChanged.connect(self.deck_changed); tools.addWidget(self.deck); self.deck.setMaximumWidth(220)
        self.button("덱 목록 새로고침",self.refresh_decks,lay)
        lay.addWidget(QLabel("질문 (선택)")); self.prompt=QLineEdit(); self.prompt.textChanged.connect(self.schedule_persist); lay.addWidget(self.prompt)
        lay.addWidget(QLabel("정답 / 해설 (선택)")); self.answer=QPlainTextEdit(); self.answer.setMaximumHeight(110); self.answer.textChanged.connect(self.schedule_persist); lay.addWidget(self.answer)
        self.save_btn=self.button("카드 저장  "+("⌘ + Return" if sys.platform=="darwin" else "Ctrl + Enter"),self.save_card,lay)
        self.save_btn.setMinimumHeight(43)
        hint=QLabel("밑줄 여러 개를 그린 뒤 한 번 저장하면 한 카드가 생성됩니다. 저장 후 같은 이미지에 새 밑줄을 그려 다음 카드를 만드세요.")
        hint.setWordWrap(True); lay.addWidget(hint)
        lay.addStretch(1)

        detail_row=QHBoxLayout(); root.addLayout(detail_row)
        self.reveal_all_masks=QCheckBox("모든 마스크 공개 (V)")
        self.reveal_all_masks.setToolTip("켜면 저장된 마스크와 작성 중인 마스크를 모두 투명하게 표시합니다. 카드 저장 내용은 바뀌지 않습니다.")
        self.reveal_all_masks.toggled.connect(self.reveal_changed)
        detail_row.addWidget(self.reveal_all_masks)
        self.delete_mode_btn=self.button("저장 마스크 삭제 (D)",self.toggle_delete_mode,detail_row)
        self.delete_mode_btn.setCheckable(True)
        self.delete_mode_btn.setToolTip("D → 저장 마스크 클릭 (흰색 포함). 기존 카드는 삭제하지 않습니다. D 또는 Esc로 종료.")
        self.saved_legend=QLabel("┄ 저장 완료")
        self.saved_legend.setStyleSheet("color:#126aa4;font-weight:600;")
        detail_row.addWidget(self.saved_legend)
        self.draft_legend=QLabel("━ 작성 중")
        self.draft_legend.setStyleSheet("color:#db342d;font-weight:600;")
        detail_row.addWidget(self.draft_legend)
        self.continuous_scroll=QCheckBox("연속 스크롤 (C)")
        self.continuous_scroll.setChecked(True)
        self.continuous_scroll.setToolTip("켜면 PDF 페이지를 연결하여 스크롤합니다. 끄면 기존 한 페이지 보기.")
        self.continuous_scroll.toggled.connect(self.continuous_changed)
        detail_row.addWidget(self.continuous_scroll)
        self.diag_toggle=QCheckBox("진단 로그"); detail_row.addWidget(self.diag_toggle)
        self.status_label=QLabel("대기 중"); self.status_label.setTextFormat(Qt.TextFormat.PlainText); self.status_label.setWordWrap(True); detail_row.addWidget(self.status_label,1)
        self.copy_btn=self.button("로그 복사",self.copy_log,detail_row)
        self.diag=QPlainTextEdit(); self.diag.setReadOnly(True); self.diag.setMaximumBlockCount(800); self.diag.setMaximumHeight(150); root.addWidget(self.diag)
        self.diag.hide(); self.copy_btn.hide()
        self.recent.currentIndexChanged.connect(lambda _:self.recent_btn.setEnabled(not self.loading and self.recent.currentData() is not None))
        self.diag_toggle.toggled.connect(self.diag.setVisible)
        self.diag_toggle.toggled.connect(self.copy_btn.setVisible)

        self.timer=QTimer(self); self.timer.setSingleShot(True); self.timer.timeout.connect(self.persist)
        QApplication.instance().installEventFilter(self)
        self.shortcuts=READER_BINDINGS
        self.mark_btn.setToolTip("Enter / ⌘+Enter · 카드 추가 또는 저장")
        self.pan_btn.setToolTip("Esc · 카드 작성 취소")
        self.undo_btn.setToolTip("Backspace / ⌘Z · 모드와 무관하게 직전 작업을 취소")
        self.mark_height.valueChanged.connect(self.schedule_persist)
        self.diag_toggle.toggled.connect(lambda enabled:self.audit_buttons() if enabled else None)
        self._toolbar_timer=QTimer(self)
        self._toolbar_timer.setInterval(50)
        self._toolbar_timer.timeout.connect(self._toolbar_tick)
        self._sync_top_tools()
        self.top_tools.show()
        self.top_tools.raise_()

    def _sync_top_tools(self):
        """Maintain overlay geometry and reserve full height only on welcome."""
        document=self.backend is not None and self.image is not None
        height=self.top_tools.layout().sizeHint().height()
        width=self.centralWidget().width()
        if self.top_slot.height()!=(10 if document else height):
            self.top_slot.setFixedHeight(10 if document else height)
        target=QRect(0,0,width,height)
        if self.top_tools.geometry()!=target:
            self.top_tools.setGeometry(target)
        if document!=self._toolbar_document:
            self._toolbar_document=document
            self._toolbar_left_at=None
            if document:
                self._hide_top_tools()
            else:
                self.top_tools.show()
                self.top_tools.raise_()

    def _toolbar_dragging(self):
        return (bool(QApplication.mouseButtons()) or self.view.start is not None or self.view.hand_drag is not None
                or self.view.pen_points is not None or self.view.erasing)

    def _show_top_tools(self):
        self._toolbar_left_at=None
        self._sync_top_tools()
        self.top_tools.show()
        self.top_tools.raise_()

    def _hide_top_tools(self):
        self._toolbar_left_at=None
        focused=QApplication.focusWidget()
        had_focus=focused is not None and (focused is self.top_tools or self.top_tools.isAncestorOf(focused))
        self.top_tools.hide()
        if had_focus and self.view.isVisible():
            self.view.setFocus()

    def _toolbar_popup(self):
        # Dropdowns can extend beyond the toolbar. Do not dismiss a selector
        # while the user is choosing the deck, page, tape or pen colour.
        popup=QApplication.activePopupWidget()
        if popup is not None:
            w=popup
            while w is not None:
                if w is self.top_tools:return True
                w=w.parentWidget()
        return any(combo.view().isVisible() for combo in
                   (self.recent,self.deck,self.tape_combo,self.pen_color))

    def _toolbar_tick(self):
        if not self.isVisible() or self.isMinimized():return
        self._sync_top_tools()
        if not self._toolbar_document:return
        visible=self.top_tools.isVisible()
        if visible and self._toolbar_popup():
            self._toolbar_left_at=None;return
        if self._toolbar_dragging():return
        if not self.isActiveWindow():
            if visible:self._hide_top_tools()
            return
        pos=self.centralWidget().mapFromGlobal(QCursor.pos())
        inside=self.top_tools.geometry().contains(pos) if visible else self.top_slot.geometry().contains(pos)
        if inside:
            if not visible:self._show_top_tools()
            else:self._toolbar_left_at=None
        elif visible:
            now=time.monotonic()
            if self._toolbar_left_at is None:self._toolbar_left_at=now
            elif now-self._toolbar_left_at>=.25:self._hide_top_tools()

    def eventFilter(self,watched,event):
        if route_reader(self,watched,event):return True
        if (watched is getattr(self,"top_slot",None) and event.type()==QEvent.Type.Enter
                and getattr(self,"_toolbar_document",False) and self.isActiveWindow()
                and not self._toolbar_dragging()):
            self._show_top_tools()
        return super().eventFilter(watched,event)

    def resizeEvent(self,e):
        super().resizeEvent(e)
        if hasattr(self,"top_tools"):self._sync_top_tools()

    def hideEvent(self,e):
        if hasattr(self,"_toolbar_timer"):self._toolbar_timer.stop()
        super().hideEvent(e)

    def changeEvent(self,e):
        super().changeEvent(e)
        if (e.type()==QEvent.Type.ActivationChange and self.isActiveWindow()
                and hasattr(self,"deck") and hasattr(self,"save_btn")
                and not self.deck.view().isVisible()):
            self.refresh_decks()

    def showEvent(self,e):
        super().showEvent(e)
        if hasattr(self,"save_btn"):self.refresh_decks()
        if hasattr(self,"_toolbar_timer"):
            self._sync_top_tools()
            if self._toolbar_document:self._hide_top_tools()
            self._toolbar_timer.start()
            self.view.schedule_continuous()
        QTimer.singleShot(0,self.audit_buttons)

    def audit_buttons(self):
        if not self.isVisible(): return
        self.log("UI · PDF="+str(bool(self.backend))+" · loading="+str(self.loading)+" · marks="+str(len(self.marks)))
        for b in (self.open_btn,self.pick_btn,self.crop_btn,self.reset_crop_btn,self.mark_btn,
                  self.pan_btn,self.undo_btn,self.clear_btn,self.delete_mode_btn,self.save_btn):
            self.log(f"{b.text()} | visible={b.isVisible()} enabled={b.isEnabled()} size={b.width()}x{b.height()}")
        self.log("창 단축키 · "+", ".join(f"{seq}={label}" for seq,_,label in self.shortcuts))

    def dragEnterEvent(self,e):
        if not self.loading and pdf_from_drop(e.mimeData()):
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragMoveEvent(self,e):
        self.dragEnterEvent(e)

    def dropEvent(self,e):
        path=pdf_from_drop(e.mimeData())
        if self.loading or not path:
            e.ignore()
            return
        e.acceptProposedAction()
        self.log("문서 drop: "+path)
        QTimer.singleShot(0,lambda:self.open_path(path) if self.isVisible() else None)

    def toggle_full(self):
        if self.isFullScreen(): self.showNormal(); self.full_btn.setText("전체 화면 (F11)")
        else: self.showFullScreen(); self.full_btn.setText("전체 화면 종료 (F11)")

    def previous_page(self):self.change_page(self.page-1)
    def next_page(self):self.change_page(self.page+1)
    def zoom_in_key(self):self.view.zoom(1.15)
    def zoom_out_key(self):self.view.zoom(1/1.15)

    def edit_bookmarks(self):
        dialog=QDialog(self);dialog.setWindowTitle("우클릭 북마크 1–10 설정")
        layout=QVBoxLayout(dialog);boxes=[]
        layout.addWidget(QLabel("카드 추가 / 저장은 항상 첫 번째입니다. 아래 10개 순서를 지정하세요."))
        for i in range(10):
            row=QHBoxLayout();layout.addLayout(row);row.addWidget(QLabel(f"북마크 {i+1}"))
            box=QComboBox();box.addItem("미지정","")
            for key,(label,_) in BOOKMARK_ACTIONS.items():box.addItem(label,key)
            box.setCurrentIndex(max(0,box.findData(self.bookmarks[i])));row.addWidget(box,1);boxes.append(box)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject);layout.addWidget(buttons)
        if dialog.exec():
            self.bookmarks=[box.currentData() for box in boxes]
            self.state["bookmarks"]=self.bookmarks
            try:save_state(self.state_path,self.state)
            except Exception:self.fail("북마크 저장 실패")
            self.status("우클릭 북마크 설정 저장")

    def run_bookmark_slot(self,index):
        key=self.bookmarks[index-1]
        if key:self.apply_bookmark(key)
        else:self.status(f"북마크 {index} 미지정 · 우클릭 북마크 설정")

    def apply_bookmark(self,key):
        if key not in BOOKMARK_ACTIONS:return
        if self.loading or not self.backend and key not in ("minimize","full"):return
        view=self.view
        selected=view.selection
        if key=="cover" or key.startswith("mask:"):
            if selected is not None and selected[0]==self.page:
                rect=selected[1];view.clear_selection()
                if key=="cover":
                    full=mark_to_page(make_mark(rect,"white"),self.crop,self.original.width(),self.original.height())["rect"] if self.crop else rect
                    self.record_covers(list(self.reader_covers.get(str(self.page),[]))+[{"rect":full,"revealed":False}],label="가림막 추가")
                    if self.covers_revealed:
                        self.cover_click_overrides.add((self.page,len(self.reader_covers[str(self.page)])-1));view.redraw_marks()
                    self.status("가림막 적용 · 카드에 포함되지 않음")
                else:
                    tape=key.split(":",1)[1];self.select_tape(tape)
                    self.remember_draft("마스크 추가")
                    self.marks.append(make_mark(rect,tape))
                    if self.reveal_all_masks.isChecked():self.mask_click_overrides.add(view.mask_key(self.marks[-1],False,self.page))
                    view.redraw_marks();self.update_controls();self.persist()
                    self.status(f"{TAPES[tape][0]} 마스크 적용 · 카드 저장으로 확정"+self.draft_status_suffix())
                return
            if key=="cover":self.toggle_cover_mode()
            else:
                self.select_tape(key.split(":",1)[1]);self.set_mode("underline")
            return
        getattr(self,BOOKMARK_ACTIONS[key][1])()

    def shortcut_help(self):
        rows=[]
        for seq,method,label in READER_BINDINGS:
            if sys.platform=="darwin":seq=seq.replace("Ctrl+","⌘").replace("Alt+","⌥")
            rows.append(f"{seq}  —  {label}")
        rows.extend(["","복습: Shift+J 하나 공개 · Shift+K 전체 공개",
                     "Shift+L 마지막 다시 가리기 · Shift+H 전체 다시 가리기",
                     "마우스: 마스크/가림막 클릭으로 열기/닫기",
                     "글자 입력칸·메뉴에서는 기본 입력키가 우선합니다."])
        QMessageBox.information(self,"PDF 카드 단축키","\n".join(rows))

    def minimize_reader(self):
        # Qt maps ControlModifier to the physical Command key on macOS.
        # Exit native full screen first; then request minimize on the window.
        if self.isFullScreen():
            self.showNormal();self.full_btn.setText("전체 화면 (F11)")
            QTimer.singleShot(450 if sys.platform=="darwin" else 0,self.showMinimized)
        else:self.showMinimized()
        self.log("리더 최소화 요청")

    def escape(self):
        if self.view.mode=="text":self.toggle_text_mode()
        elif self.view.mode in ("pen","erase","cover"):self.exit_pen_mode()
        elif self.view.mode=="delete": self.toggle_delete_mode()
        elif self.view.mode=="hand":self.selection_mode()
        elif self.view.selection is not None:self.view.clear_selection()
        elif self.view.mode=="underline" or self.draft_count(): self.cancel_card()
        elif self.isFullScreen(): self.toggle_full()

    def copy_log(self):
        try:
            logfile=self.data_dir/"diagnostics.log"
            text=logfile.read_text(encoding="utf-8",errors="replace") if logfile.exists() else self.diag.toPlainText()
            QApplication.clipboard().setText(text)
            self.status_label.setText("로그 복사 완료")
        except Exception: self.fail("로그 복사 실패")

    def refresh_recent(self):
        self.recent.clear()
        self.recent.addItem("최근 문서",None)
        for path in self.state.get("recent",[]):
            if isinstance(path,str): self.recent.addItem(Path(path).name,path)
        self.recent_btn.setEnabled(self.recent.count()>1)
        if self.recent.count()>1: self.recent.setCurrentIndex(1)

    def refresh_decks(self,*_,allow_loading=False):
        """Synchronize by stable deck ID, preserving an active selection and draft.

        Fetch first and mutate the widget only after a successful read so a
        temporary collection error cannot blank the list.
        """
        if (self.loading and not allow_loading) or not self.mw.col:return False
        old=self.deck.currentData()
        initialized=self._decks_loaded
        try:
            decks=self.mw.col.decks
            entries=[]
            # Newer Anki versions filter in a single backend call; older APIs
            # retain the previous compatible per-deck check.
            try:
                rows=decks.all_names_and_ids(skip_empty_default=False,include_filtered=False)
                entries=[(str(item.name),int(item.id)) for item in rows]
            except TypeError:
                for item in decks.all_names_and_ids():
                    name,did=str(item.name),int(item.id)
                    d=decks.get(did,default=False)
                    if d is not None and not d.get("dyn",0):entries.append((name,did))
            existing=[(self.deck.itemText(i),self.deck.itemData(i)) for i in range(self.deck.count())]
            target=old
            if not initialized:
                if target is None:
                    try:target=int(decks.current()["id"])
                    except Exception:pass
                if target not in {did for _,did in entries}:target=entries[0][1] if entries else None
            changed=entries!=existing
            if changed or not initialized:
                previous_block=self.deck.blockSignals(True)
                try:
                    if changed:
                        self.deck.clear()
                        for name,did in entries:self.deck.addItem(name,did)
                    self.deck.setCurrentIndex(self.deck.findData(target) if target is not None else -1)
                finally:self.deck.blockSignals(previous_block)
                self._decks_loaded=True
                self.log(f"덱 목록 갱신 · {len(entries)}개 · 선택 ID: {self.deck.currentData()} (기존: {old})")
            if hasattr(self,"save_btn"):self.update_controls()
            if old is not None and self.deck.currentData() is None:
                self.status("선택한 덱이 삭제되었거나 사용할 수 없습니다. 저장할 덱을 다시 선택하세요. 작성 중인 마스크는 유지됩니다.")
                self.schedule_persist()
            return True
        except Exception:
            self.log("덱 목록 읽기 실패:\n"+traceback.format_exc())
            self.status("덱 목록 읽기 실패 · 기존 목록 유지 · 다시 열어 재시도")
            return False

    def deck_changed(self,*_):
        self.schedule_persist()
        if hasattr(self,"save_btn"): self.update_controls()

    def choose_pdf(self):
        if self.loading:return
        self.log("PDF / HTML 파일 선택 창 요청")
        file,_=QFileDialog.getOpenFileName(self,"PDF / HTML 선택",str(Path(self.path).parent if self.path else Path.home()),"PDF / HTML (*.pdf *.PDF *.html *.HTML *.htm *.HTM *.xhtml *.XHTML);;PDF (*.pdf *.PDF);;HTML (*.html *.HTML *.htm *.HTM *.xhtml *.XHTML)")
        if file: self.open_path(file)

    def open_recent(self):
        path=self.recent.currentData()
        if path: self.open_path(path)

    def selected_tape(self):
        return tape_key(self.tape_combo.currentData())

    def select_tape(self,key):
        idx=self.tape_combo.findData(tape_key(key))
        if idx>=0:self.tape_combo.setCurrentIndex(idx)
        self.tape_activated()

    def tape_activated(self,*_):
        self.view.setFocus()
        self.schedule_persist()
        self.log("마스킹 테이프: "+self.selected_tape())

    def schedule_persist(self,*_):
        if not self.loading and self.path and hasattr(self,"timer"):
            self.timer.start(250)

    def persist(self):
        if not self.path or self.loading: return
        try:
            self.state["bookmarks"]=self.bookmarks
            self.state["continuous_scroll"]=self.continuous_scroll.isChecked()
            p=str(self.path)
            self.state["docs"][document_state_key(p,self.html_revision)]={
                "page":self.page,"crop":self.crop,"marks":self.marks,"draft_pages":{str(p):m for p,m in self._draft_pages.items() if m},
                "prompt":self.prompt.text(),"answer":self.answer.toPlainText(),
                "mask":True,"deck":self.deck.currentData(),"tape":self.selected_tape(),
                "mark_height":self.mark_height.value(),"saved_count":self.saved_count,
                "saved_masks":self.saved_masks,"ink":self.ink,"reader_covers":self.reader_covers,
                "pen_color":self.pen_color.currentData(),"pen_width":self.pen_width.value(),
            }
            if self.html_revision:self.state.setdefault("html_latest",{})[p]=self.html_revision
            recent=[x for x in self.state["recent"] if x!=p]
            self.state["recent"]=[p]+recent[:19]
            save_state(self.state_path,self.state)
        except Exception:
            self.log("상태 저장 실패:\n"+traceback.format_exc())
            self.status("PDF 마스크 상태 저장 실패 · 진단 로그 확인 (현재 창의 마스크는 유지됨)")

    def open_path(self,path):
        if self.loading:return
        path=str(Path(path).expanduser().resolve())
        if not self.confirm_discard("문서를 변경"): return
        self.persist()
        if self.path==path and self.backend and not is_html(path): self.status("이미 열려 있는 PDF입니다."); return
        self.loading=True
        new=None
        try:
            self.status("HTML을 PDF로 변환하는 중… (최초 변환 시 시간이 걸립니다.)" if is_html(path) else "PDF를 여는 중… 첫 실행 시 렌더러 초기화에 시간이 걸릴 수 있습니다.")
            self.update_controls()
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            QApplication.processEvents()
            revision=None; html_info=None; render_path=path
            previous_revision=self.state.get("html_latest",{}).get(path)
            if is_html(path):
                render_path,revision,html_info=prepare_html(path,self.data_dir/"render_cache",self.log)
                if self.path==path and self.backend and self.html_revision==revision:
                    self.status("이미 열려 있는 HTML입니다. · 변환 캐시 재사용")
                    return
                if str(Path(self.mw.pm.profileFolder()))!=str(self.profile) or not self.mw.col:
                    raise RuntimeError("변환 중 Anki 프로필이 변경되었습니다.")
            new,first=open_pdf(render_path,self.data_dir/"render_cache",self.log)
            state=self.state.get("docs",{}).get(document_state_key(path,revision),{})
            page=max(0,min(new.count-1,int(state.get("page",0))))
            raw=first if page==0 else new.render(page)
            image=self.as_image(raw)
            crop=state.get("crop")
            crop=None
            marks=[]
            if self.backend: self.backend.close()
            self.backend=new; new=None; self.path=path; self.html_revision=revision
            self.undo_history.clear()
            self.page=page; self.original=image; self.image_page=page;self.document_sizes=None;self.crop=crop; self._draft_pages={};self.marks=marks
            self.reader_covers={};self.covers_revealed=False;self.mask_click_overrides.clear();self.cover_click_overrides.clear()
            self.selected_text="";self.text_rect=None;self.text_page=None
            self.saved_count=int(state.get("saved_count",0))
            self.saved_masks={}
            for pg, entries in state.get("saved_masks",{}).items():
                for m in entries:
                    try:
                        rect,key=mark_parts(m)
                        self.saved_masks.setdefault(str(pg),[]).append(make_mark(rect,key))
                    except (ValueError,TypeError):
                        self.log(f"손상된 저장 마스크 건너뜀: {pg}")
            self.ink={}
            for pg,strokes in state.get("ink",{}).items():
                for stroke in strokes:
                    try:self.ink.setdefault(str(pg),[]).append(make_stroke(stroke["points"],stroke["color"],stroke["width"]))
                    except (ValueError,TypeError,KeyError,OverflowError):
                        self.log(f"손상된 펜 획 건너뜀: {pg}")
            for pg,covers in state.get("reader_covers",{}).items():
                for cover in covers:
                    if isinstance(cover,dict) and valid_rect(cover.get("rect")):
                        self.reader_covers.setdefault(str(pg),[]).append({"rect":list(map(float,cover["rect"])),"revealed":bool(cover.get("revealed"))})
            idx=self.pen_color.findData(state.get("pen_color",DEFAULT_PEN_COLOR))
            self.pen_color.setCurrentIndex(max(0,idx))
            self.pen_width.setValue(int(state.get("pen_width",3)))
            self.prompt.clear()
            self.answer.clear()
            self.mask.setChecked(True)
            self.select_tape(state.get("tape",self.selected_tape()))
            self.mark_height.setValue(int(state.get("mark_height",2)))
            self.refresh_decks(allow_loading=True)
            if state.get("deck") is not None:
                i=self.deck.findData(state.get("deck"))
                # A deleted remembered deck must not silently save elsewhere.
                self.deck.setCurrentIndex(i)
            self.render_display()
            self.set_mode("pan")
            if html_info:
                warning_count=len(html_info.get("blocked",[]))+len(html_info.get("missing",[]))
                detail=("변경 감지 · 이전 버전 마스크 보존 | " if previous_revision and previous_revision!=revision else "")
                self.status(f"HTML 열기 완료 · {'캐시 재사용' if html_info.get('cache_hit') else 'PDF 자동 변환'} | {detail}{self.backend.count}페이지 | {image.width()} × {image.height()} px"+(f" | 리소스 {warning_count}건 누락/차단 · 진단 로그 확인" if warning_count else ""))
            else:self.status(f"PDF 열기 완료 | {self.backend.name} | {image.width()} × {image.height()} px")
        except Exception:
            if new:
                try:new.close()
                except Exception:pass
            self.fail("HTML 열기/변환 실패" if is_html(path) else "PDF 열기 실패")
        finally:
            QApplication.restoreOverrideCursor()
            self.loading=False
            self.persist(); self.refresh_recent()
            i=self.recent.findData(self.path)
            if i>=0:self.recent.setCurrentIndex(i)
            self.update_controls()
            self.audit_buttons()

    def as_image(self,raw,quiet=False):
        image=QImage.fromData(raw) if isinstance(raw,bytes) else raw
        if image is None or image.isNull(): raise RuntimeError("PDF 페이지 이미지 생성 실패")
        # Qt PDF can return transparent pixels for unpainted paper.
        # Composite onto opaque white before display, crop, and media export.
        opaque=QImage(image.size(), QImage.Format.Format_RGB32)
        opaque.fill(QColor("#ffffff"))
        painter=QPainter(opaque)
        try:
            painter.drawImage(0,0,image)
        finally:
            painter.end()
        if not quiet:self.log(f"PDF image: {image.width()}x{image.height()} | source alpha={image.hasAlphaChannel()} | output alpha={opaque.hasAlphaChannel()}")
        return opaque

    def ensure_full_image(self):
        if self.image_page!=self.page or self.original is None:
            self.original=self.as_image(self.backend.render(self.page));self.image_page=self.page
        if self.crop is None:self.image=self.original
        else:
            x,y,w,h=crop_pixels(self.crop,self.original.width(),self.original.height())
            self.image=self.original.copy(QRect(x,y,w,h))

    def toggle_continuous(self):
        if self.continuous_scroll.isEnabled():self.continuous_scroll.toggle()

    def continuous_changed(self,enabled):
        if self.loading:return
        if self.backend:
            if enabled and self.crop is not None:
                self.continuous_scroll.blockSignals(True);self.continuous_scroll.setChecked(False);self.continuous_scroll.blockSignals(False)
                self.status("영역 지정 중에는 연속 스크롤을 사용할 수 없습니다.")
                return
            try:
                self.ensure_full_image()
                self.render_display()
            except Exception:
                self.continuous_scroll.blockSignals(True);self.continuous_scroll.setChecked(not enabled);self.continuous_scroll.blockSignals(False)
                self.fail("연속 스크롤 전환 실패");return
            self.status("연속 스크롤 켜짐" if self.continuous_scroll.isChecked() else "한 페이지 보기")
        self.state["continuous_scroll"]=self.continuous_scroll.isChecked()
        if self.path:self.persist()
        else:
            try:save_state(self.state_path,self.state)
            except Exception:self.log("연속 스크롤 설정 저장 실패:\n"+traceback.format_exc())

    def render_display(self):
        if self.original is None:return
        x,y,w,h=crop_pixels(self.crop,self.original.width(),self.original.height())
        self.image=self.original if self.crop is None else self.original.copy(QRect(x,y,w,h))
        self.pages.setCurrentWidget(self.view)
        self._sync_top_tools()
        if self.continuous_scroll.isChecked() and self.crop is None:
            try:
                if self.document_sizes is None:self.document_sizes=page_pixel_sizes(self.backend)
                self.view.set_continuous(self.document_sizes,self.image)
            except Exception:
                self.log("연속 스크롤 지오메트리 오류, 한 페이지 보기로 복구:\n"+traceback.format_exc())
                self.continuous_scroll.blockSignals(True);self.continuous_scroll.setChecked(False);self.continuous_scroll.blockSignals(False)
                self.view.set_image(self.image)
                self.status("연속 스크롤 초기화 실패 · 진단 로그 확인")
        else:self.view.set_image(self.image)
        self.view.setFocus()
        if self.crop: self.view.fit("page")
        self.update_controls()

    def page_saved_entries(self):
        if self.original is None:return []
        if self.crop is None:return list(enumerate(self.saved_masks.get(str(self.page),[])))
        result=[]
        for i,mark in enumerate(self.saved_masks.get(str(self.page),[])):
            visible=mark_from_page(mark,self.crop,self.original.width(),self.original.height())
            if visible is not None:result.append((i,visible))
        return result

    def page_saved_masks(self):
        return [mark for _,mark in self.page_saved_entries()]

    def toggle_text_mode(self):
        # Historical shortcut compatibility: T enters ordinary reading mode,
        # never a separate text-only mode.
        self.selection_mode()

    def has_text_selection(self):
        selection=self.view.selection
        return bool(selection is not None and selection[0]==self.page and valid_rect(selection[1]))

    def extract_region_text(self,rect):
        page_rect=rect
        if self.crop:
            self.ensure_full_image()
            page_rect=mark_to_page(make_mark(rect,"yellow"),self.crop,self.original.width(),self.original.height())["rect"]
        text="";method="PDF 텍스트"
        try:text=self.backend.extract_text(self.page,page_rect) or ""
        except Exception:self.log("PDF 글자 추출 오류:\n"+traceback.format_exc())
        if not text.strip():
            self.ensure_full_image()
            x,y,w,h=crop_pixels(page_rect,self.original.width(),self.original.height())
            region=self.original.copy(QRect(x,y,w,h))
            buf=QBuffer();buf.open(QIODevice.OpenModeFlag.WriteOnly)
            if not region.save(buf,"PNG"):raise RuntimeError("OCR 이미지 인코딩 실패")
            png=bytes(buf.data());buf.close()
            text,method=ocr_png(png,self.data_dir/"render_cache")
        return text.strip(),method

    def select_text(self,rect):
        if not self.backend or self.loading or not valid_rect(rect):return
        self.text_page=self.page;self.text_rect=rect;self.selected_text=""
        self.view.redraw_text_highlight()
        self.loading=True;self.update_controls()
        self.status("선택 영역 글자 읽는 중…")
        try:
            text,method=self.extract_region_text(rect)
            self.selected_text=text
            if text:self.status(f"{method} · {len(text)}글자 선택됨 · ⌘C/Ctrl+C 또는 우클릭 복사")
            else:self.status("선택 영역에 읽을 수 있는 글자가 없습니다.")
        except Exception:
            self.log("선택 영역 글자 읽기 실패:\n"+traceback.format_exc())
            self.status("텍스트 또는 로컬 OCR 인식 실패 · 진단 로그 확인")
        finally:
            self.loading=False;self.update_controls();self.view.setFocus()

    def copy_selection(self):
        if self.loading or not self.backend:return
        if not self.has_text_selection():
            self.status("읽기 모드에서 복사할 글자를 드래그하세요.");return
        _,rect=self.view.selection
        if self.text_page!=self.page or self.text_rect!=rect or not self.selected_text:
            self.select_text(rect)
        if self.selected_text:
            QApplication.clipboard().setText(self.selected_text)
            self.status(f"글자 {len(self.selected_text)}개 클립보드 복사 완료")

    def copy_page_text(self):
        if self.loading or not self.backend:return
        # Whole-page copy must not replace the selection's cached text.
        prior=(self.text_page,self.text_rect,self.selected_text)
        try:
            self.select_text([0,0,1,1])
            if self.selected_text:
                QApplication.clipboard().setText(self.selected_text)
                self.status(f"현재 페이지 {len(self.selected_text)}글자 복사 완료")
        finally:
            self.text_page,self.text_rect,self.selected_text=prior

    def page_cover_entries(self):
        covers=self.reader_covers.get(str(self.page),[])
        if self.crop is None:return list(enumerate(covers))
        out=[]
        for i,cover in enumerate(covers):
            m=mark_from_page(make_mark(cover["rect"],"white"),self.crop,self.original.width(),self.original.height())
            if m is not None:out.append((i,dict(cover,rect=m["rect"])))
        return out

    def remember_undo(self,kind,label,data,page=None):
        if self.loading or not self.backend or self.undoing:return
        self.undo_history.append({"kind":kind,"label":label,"page":self.page if page is None else page,"data":data})
        # Bound memory while retaining a long sequence of edits.
        if len(self.undo_history)>500:del self.undo_history[:-500]

    def can_undo(self):
        return bool(self.undo_history)

    def remember_draft(self,label):
        self.remember_undo("draft",label,{
            "draft_pages":{p:list(m) for p,m in self._draft_pages.items() if m},"crop":self.crop,
            "prompt":self.prompt.text(),"answer":self.answer.toPlainText(),
            "overrides":{k for k in self.mask_click_overrides if not k[1]},
        })

    def discard_committed_draft_history(self):
        # Saving a note is a commit. Never make a reader undo silently delete
        # existing Anki cards, media or review history.
        self.undo_history[:]=[e for e in self.undo_history if not (
            e["kind"]=="draft" or e["kind"]=="mask_click" and not e["data"][0][1])]

    def restore_undo_entry(self,entry):
        kind=entry["kind"];page=entry["page"];data=entry["data"]
        self.undoing=True
        try:
            if kind=="draft":
                if self.page!=page:
                    self.change_page(page)
                    if self.page!=page:return False
                changed_crop=self.crop!=data["crop"]
                self.crop=data["crop"]
                if changed_crop:
                    self.ensure_full_image()
                    if self.crop is not None and self.continuous_scroll.isChecked():
                        self.continuous_scroll.blockSignals(True)
                        self.continuous_scroll.setChecked(False)
                        self.continuous_scroll.blockSignals(False)
                    self.render_display()
                self._draft_pages={p:list(m) for p,m in data["draft_pages"].items()}
                self.prompt.setText(data["prompt"]);self.answer.setPlainText(data["answer"])
                self.mask_click_overrides={k for k in self.mask_click_overrides if k[1]}|data["overrides"]
                if self.view.mode in ("crop","delete"):self.set_mode("pan")
            elif kind=="cover":
                covers,overrides=data
                self.reader_covers[str(page)]=list(covers)
                self.cover_click_overrides={k for k in self.cover_click_overrides if k[0]!=page}|overrides
            elif kind=="ink":
                self.ink[str(page)]=list(data)
            elif kind=="saved_delete":
                removed,overrides=data
                saved=self.saved_masks.setdefault(str(page),[])
                for index,mark in removed:saved.insert(min(index,len(saved)),mark)
                self.mask_click_overrides.update(overrides)
            elif kind=="mask_click":
                key,was_present=data
                if was_present:self.mask_click_overrides.add(key)
                else:self.mask_click_overrides.discard(key)
            elif kind=="cover_click":
                key,was_present=data
                if was_present:self.cover_click_overrides.add(key)
                else:self.cover_click_overrides.discard(key)
            elif kind=="mask_reveal":
                previous,overrides=data
                self.reveal_all_masks.blockSignals(True)
                try:self.reveal_all_masks.setChecked(previous)
                finally:self.reveal_all_masks.blockSignals(False)
                self.mask_click_overrides=set(overrides)
            elif kind=="cover_reveal":
                self.covers_revealed,self.cover_click_overrides=data[0],set(data[1])
            else:return False
            self.view.clear_selection()
            self.view.redraw_ink();self.view.redraw_marks()
            self.view.setFocus();self.persist()
            return True
        except Exception:
            self.log("통합 되돌리기 실패:\n"+traceback.format_exc())
            self.status("되돌리기 실패 · 진단 로그 확인")
            return False
        finally:self.undoing=False

    def undo_entry(self,index):
        if self.loading or not self.backend or not self.undo_history:return
        entry=self.undo_history[index]
        if self.restore_undo_entry(entry):
            self.undo_history.pop(index)
            self.update_controls()
            self.status(f"되돌림: {entry['label']} · {entry['page']+1}페이지 · 남은 작업 {len(self.undo_history)}개")

    def can_undo_cover(self):
        return self.can_undo()

    def record_covers(self,covers,page=None,label="가림막 변경"):
        if self.loading or not self.backend:return
        page=self.page if page is None else page
        prior=list(self.reader_covers.get(str(page),[]))
        if covers==prior:return
        self.remember_undo("cover",label,(prior,{k for k in self.cover_click_overrides if k[0]==page}),page)
        self.reader_covers[str(page)]=covers
        self.cover_click_overrides={k for k in self.cover_click_overrides if k[0]!=page}
        self.view.redraw_marks();self.update_controls();self.persist()

    def add_cover(self,rect):
        if self.view.mode!="cover" or not valid_rect(rect):return
        if self.crop:
            rect=mark_to_page(make_mark(rect,"white"),self.crop,self.original.width(),self.original.height())["rect"]
        self.record_covers(list(self.reader_covers.get(str(self.page),[]))+[{"rect":rect,"revealed":False}],label="가림막 추가")
        self.status("가림막 저장 · Anki 카드에는 포함되지 않음")

    def toggle_cover(self,index,page=None):
        page=self.page if page is None else page
        covers=list(self.reader_covers.get(str(page),[]))
        if index is None or not 0<=index<len(covers):return
        if self.covers_revealed:
            k=(page,index)
            self.remember_undo("cover_click","가림막 공개/재가리기",(k,k in self.cover_click_overrides),page)
            if k in self.cover_click_overrides:self.cover_click_overrides.remove(k)
            else:self.cover_click_overrides.add(k)
            self.view.redraw_marks();self.update_controls();return
        covers[index]=dict(covers[index],revealed=not covers[index].get("revealed",False))
        self.record_covers(covers,page,label="가림막 공개/재가리기")

    def delete_cover(self,index):
        covers=list(self.reader_covers.get(str(self.page),[]))
        if index is None or not 0<=index<len(covers):return
        covers.pop(index);self.record_covers(covers,label="가림막 삭제")

    def undo_cover(self):
        self.undo_current_tool()

    def toggle_cover_mode(self):
        if self.view.mode=="cover":self.exit_pen_mode()
        else:self.enter_pen_mode("cover")

    def toggle_covers_revealed(self):
        if self.loading or not self.backend:return
        self.remember_undo("cover_reveal","가림막 전체 공개/재가리기",(self.covers_revealed,set(self.cover_click_overrides)))
        self.cover_click_overrides.clear()
        self.covers_revealed=not self.covers_revealed
        self.view.redraw_marks();self.update_controls()
        self.status("리더 전용 흰색 가림막 전체 공개" if self.covers_revealed else "리더 전용 흰색 가림막 다시 가리기")

    def page_ink(self):
        return self.ink.get(str(self.page),[])

    def pen_settings_changed(self,*_):
        self.schedule_persist()

    def can_undo_ink(self):
        return self.can_undo()

    def record_ink(self,strokes,label="펜 변경"):
        if self.loading or not self.backend:return
        prior=list(self.page_ink())
        if strokes==prior:return
        if not (self.view.erasing and self.view.erase_recorded):
            self.remember_undo("ink",label,prior)
            if self.view.erasing:self.view.erase_recorded=True
        self.ink[str(self.page)]=strokes
        self.view.redraw_ink();self.update_controls();self.persist()

    def add_ink(self,stroke):
        if self.view.mode=="pen":self.record_ink(list(self.page_ink())+[stroke],"펜 획 추가")

    def erase_ink(self,index):
        strokes=list(self.page_ink())
        if 0<=index<len(strokes):
            strokes.pop(index);self.record_ink(strokes,"펜 지우개")

    def undo_ink(self):
        self.undo_current_tool()

    def clear_ink(self):
        if not self.page_ink() or self.loading:return
        reply=QMessageBox.question(self,"펜 전체 삭제","현재 페이지의 펜 획을 모두 삭제하시겠습니까? 마스크 및 이미 저장된 카드는 유지됩니다.",
            QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
        if reply==QMessageBox.StandardButton.Yes:self.record_ink([],"펜 전체 삭제");self.view.setFocus()

    def enter_pen_mode(self,mode):
        if self.loading or not self.backend:return
        if self.view.mode not in ("pen","erase","cover"):
            prior=self.delete_return_mode if self.view.mode=="delete" else self.view.mode
            if prior=="text":prior=self.text_return_mode
            self.pen_return_mode=prior if prior in ("pan","hand","underline") else "pan"
        self.set_mode(mode)
        messages={"pen":"펜 · 자유롭게 그리기 | E 지우개 | W 흰색 가림막 | P/Esc 종료",
                  "erase":"펜 지우개 · 획을 클릭/드래그하여 삭제 | P 펜 | E/Esc 종료",
                  "cover":"리더 전용 흰색 가림막 · 드래그하여 가리기 | 클릭하여 열기/닫기 | Shift+W 전체 공개 | W/Esc 종료"}
        self.status(messages[mode])

    def exit_pen_mode(self):
        self.set_mode(self.pen_return_mode)
        self.status("펜 모드 종료 · 기존 마스크 유지")

    def toggle_pen_mode(self):
        if self.view.mode=="pen":self.exit_pen_mode()
        else:self.enter_pen_mode("pen")

    def toggle_eraser_mode(self):
        if self.view.mode=="erase":self.exit_pen_mode()
        else:self.enter_pen_mode("erase")

    def undo_current_tool(self):
        if self.loading or not self.backend:return
        if not self.can_undo():
            self.status("되돌릴 작업이 없습니다.");return
        self.undo_entry(-1)

    def can_undo_saved_delete(self):
        return any(e["kind"]=="saved_delete" and e["page"]==self.page for e in self.undo_history)

    def toggle_delete_mode(self):
        if self.loading or not self.backend:return
        if self.view.mode=="delete":
            self.set_mode(self.delete_return_mode)
            self.status("저장 마스크 삭제 모드 종료")
        elif self.page_saved_masks():
            self.delete_return_mode=self.pen_return_mode if self.view.mode in ("pen","erase","cover") else self.view.mode if self.view.mode in ("pan","hand","underline") else "pan"
            self.set_mode("delete")
            self.status("삭제 모드 · 저장 마스크(흰색 포함)를 클릭하면 삭제 · D/Esc 종료")
        else:self.status("삭제할 저장 마스크가 없습니다.")

    def record_saved_deletion(self,indices):
        if self.loading or not self.backend:return
        saved=self.saved_masks.get(str(self.page),[])
        selected=sorted({i for i in indices if isinstance(i,int) and 0<=i<len(saved)})
        if not selected:return
        removed=[(i,saved[i]) for i in selected]
        overrides={self.view.mask_key(mark,True,self.page) for _,mark in removed}
        self.remember_undo("saved_delete",f"저장 마스크 {len(selected)}개 삭제",(removed,overrides & self.mask_click_overrides))
        for i in reversed(selected):
            mark=saved.pop(i)
            self.mask_click_overrides.discard(self.view.mask_key(mark,True,self.page))
        self.view.redraw_marks();self.update_controls()
        self.status(f"저장 마스크 {len(selected)}개 삭제 · 기존 Anki 카드는 유지")
        self.persist()

    def delete_saved_mask(self,index):
        if index is not None:self.record_saved_deletion([index])

    def clear_saved_page(self):
        if self.loading or not self.backend:return
        count=len(self.saved_masks.get(str(self.page),[]))
        if not count:return
        reply=QMessageBox.question(self,"저장 마스크 전체 삭제",f"현재 페이지의 저장 마스크 {count}개를 삭제하시겠습니까?\n이미 생성된 카드는 유지되며, 작성 중인 마스크는 삭제하지 않습니다.",
            QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
        if reply==QMessageBox.StandardButton.Yes:
            self.record_saved_deletion(range(count))

    def undo_saved_delete(self):
        # Keep the explicit saved-mask restoration action for existing users.
        # Remove its record from the same timeline to prevent a double undo.
        if self.loading or not self.backend:return
        for index in range(len(self.undo_history)-1,-1,-1):
            entry=self.undo_history[index]
            if entry["kind"]=="saved_delete" and entry["page"]==self.page:
                self.undo_entry(index);return

    def toggle_reveal(self):
        if self.reveal_all_masks.isEnabled():
            self.reveal_all_masks.toggle()

    def reveal_changed(self,*_):
        self.remember_undo("mask_reveal","마스크 전체 공개/재가리기",(not self.reveal_all_masks.isChecked(),set(self.mask_click_overrides)))
        self.mask_click_overrides.clear()
        self.view.redraw_marks()
        self.view.setFocus()
        self.update_controls()
        self.log(f"마스크 전체 공개={self.reveal_all_masks.isChecked()} | 저장={len(self.page_saved_masks())} | 작성={len(self.marks)}")

    def has_draft(self):
        return bool(self.draft_count() or self.prompt.text().strip() or self.answer.toPlainText().strip())

    def confirm_discard(self,action):
        if not self.has_draft():return True
        result=QMessageBox.question(self,"작업 변경",f"{action}하면 저장하지 않은 현재 카드의 밑줄과 질문/정답이 지워집니다. 계속할까요?",
                                   QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
        return result==QMessageBox.StandardButton.Yes

    def reset_draft(self):
        self.mask_click_overrides={k for k in self.mask_click_overrides if k[1]}
        self._draft_pages={}
        self.prompt.clear()
        self.answer.clear()

    def change_page(self,page):
        if self.loading:return
        if not self.backend or not 0<=page<self.backend.count or page==self.page:
            self.update_controls();return
        cropped=self.crop is not None
        if cropped:
            if not self.undoing and not self.confirm_discard("지정된 문제 영역에서 다른 페이지로 이동"):
                self.update_controls();return
            if self.has_draft() and not self.undoing:self.remember_draft("문제 영역 페이지 변경")
        mode=self.view.mode
        if mode=="crop":mode="pan"
        if self.view.continuous:
            self.view.activate_page(page);self.view.scroll_to_page(page)
            self.update_controls();self.persist();return
        self.loading=True
        try:
            self.status("페이지 렌더링 중…")
            self.update_controls()
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            QApplication.processEvents()
            im=self.as_image(self.backend.render(page))
            if cropped:self.reset_draft()
            self.page=page; self.original=im; self.image_page=page;self.crop=None
            self.set_mode(mode);self.render_display()
            self.status(f"{page+1}페이지 | {im.width()} × {im.height()} px | {self.backend.name}"+self.draft_status_suffix())
        except Exception: self.fail("페이지 렌더링 실패")
        finally:
            QApplication.restoreOverrideCursor(); self.loading=False
            self.update_controls(); self.persist()

    def set_mode(self,mode):
        if self.backend is None: return
        self.view.set_mode(mode)
        self.view.setFocus()
        labels={"underline":"마스크 모드: 암기할 부분을 드래그하세요.","crop":"영역 지정: 문제 전체를 사각형으로 드래그하세요.","pan":"읽기 모드: 드래그해서 글자 복사(⌘C/Ctrl+C) 또는 우클릭 북마크.","hand":"손바닥 모드: 왼쪽 버튼을 누른 채 문서를 이동하세요.","delete":"저장 마스크 삭제 모드: 저장 마스크 클릭. D/Esc 종료.","pen":"펜 모드: 자유롭게 그리기.","erase":"펜 지우개: 펜 획을 클릭하거나 드래그.","cover":"흰색 가림막: 리더 전용 가림. 드래그 또는 클릭.","text":"글자 선택: 영역 드래그 후 복사."}
        self.mode_label.setText(labels[mode])
        self.view.redraw_marks()
        self.update_controls()

    def context_card_action(self):
        if self.loading or not self.backend:return
        if self.draft_count():self.save_card()
        else:self.set_mode("underline")

    def hand_mode(self):
        if self.backend and not self.loading:
            self.set_mode("hand")
            self.status("손바닥 (H) · 왼쪽 드래그로 PDF 이동 · 클릭은 마스크/가림막 공개 · R/Esc 영역 선택")

    def selection_mode(self):
        if self.backend and not self.loading:
            if self.view.mode!="pan":self.set_mode("pan")
            self.status("읽기 모드 · 드래그 후 ⌘C/Ctrl+C 복사 또는 우클릭 북마크")

    def card_action(self):
        if self.loading or not self.backend: return
        if self.view.mode=="text":self.toggle_text_mode()
        elif self.view.mode in ("pen","erase","cover"):
            self.exit_pen_mode()
        elif self.view.mode=="delete":
            self.toggle_delete_mode()
        elif self.draft_count() and self.view.mode in ("pan","hand","underline"):
            self.save_card()
        elif self.view.mode != "underline":
            self.set_mode("underline")
        else: self.status("마스크를 먼저 지정하세요.")

    def cancel_card(self):
        if self.confirm_discard("카드 작성을 취소"):
            if self.has_draft():self.remember_draft("카드 작성 취소")
            self.reset_draft(); self.set_mode("pan"); self.persist()

    def start_underline(self):
        self.set_mode("underline")

    def start_crop(self):
        if self.original is None:return
        if self.view.continuous:self.continuous_scroll.setChecked(False)
        if not self.confirm_discard("문제 영역을 새로 지정"):return
        if self.has_draft() or self.crop is not None:self.remember_draft("이전 문제 영역 초기화")
        self.reset_draft();self.crop=None
        self.set_mode("crop");self.render_display();self.persist()

    def apply_crop(self,r):
        if self.original is None or not valid_rect(r):return
        self.remember_draft("문제 영역 지정")
        self.crop=r
        self.set_mode("underline");self.render_display();self.persist()
        self.status(f"문제 영역 지정 완료 | {self.image.width()} × {self.image.height()} px")

    def reset_crop(self):
        if self.original is None:return
        if self.crop is None and self.view.mode!="crop":return
        if not self.confirm_discard("페이지 전체로 복귀"):return
        self.remember_draft("페이지 전체로 복귀")
        self.reset_draft();self.crop=None
        self.set_mode("underline");self.render_display();self.persist()
        self.status("페이지 전체 사용")

    def add_mark(self,mark):
        if self.loading:return
        if self.view.mode!="underline" or not valid_rect(mark):return
        self.add_marks_across_pages([(self.page,mark)])

    def add_marks_across_pages(self,parts):
        if self.loading or self.view.mode!="underline":return
        parts=[(page,r) for page,r in parts if 0<=page<self.backend.count and valid_rect(r)]
        if not parts:return
        if self.crop is not None and any(page!=self.page for page,r in parts):return
        self.remember_draft("여러 페이지 마스크 추가" if len(parts)>1 else "마스크 추가")
        tape=self.selected_tape()
        for page,r in parts:self._draft_pages.setdefault(page,[]).append(make_mark(r,tape))
        self.view.redraw_marks();self.update_controls();self.persist()
        self.status("마스크 작성 중"+self.draft_status_suffix())

    def undo_mark(self):
        self.undo_current_tool()

    def clear_marks(self):
        if not self.draft_count():return
        self.remember_draft("작성 마스크 전체 삭제")
        self.mask_click_overrides={k for k in self.mask_click_overrides if k[1]}
        self._draft_pages={};self.view.redraw_marks();self.update_controls();self.persist()

    def mask_changed(self,*_):
        if hasattr(self,"view"):self.view.redraw_marks()
        self.schedule_persist()

    def update_controls(self):
        self.pick_btn.setEnabled(not self.loading)
        self.open_btn.setEnabled(not self.loading)
        self.recent_btn.setEnabled(not self.loading and self.recent.currentData() is not None)
        ready=self.backend is not None and self.image is not None and not self.loading
        self.page_spin.blockSignals(True)
        self.page_spin.setMaximum(self.backend.count if self.backend else 1);self.page_spin.setValue(self.page+1)
        self.page_spin.blockSignals(False)
        self.page_label.setText(f"/ {self.backend.count if self.backend else 0}")
        self.prev_btn.setEnabled(ready and self.page>0)
        self.next_btn.setEnabled(ready and self.page<self.backend.count-1 if self.backend else False)
        self.page_spin.setEnabled(ready)
        for b in (self.crop_btn,self.reset_crop_btn,self.mark_btn,self.pan_btn,self.fit_page_btn,self.fit_width_btn,self.zoom_out,self.zoom_in):
            b.setEnabled(ready)
        self.undo_btn.setEnabled(ready and self.can_undo());self.clear_btn.setEnabled(ready and bool(self.draft_count()))
        self.save_btn.setEnabled(ready and bool(self.draft_count()) and self.deck.currentData() is not None)
        self.reveal_all_masks.setEnabled(ready)
        self.text_btn.setEnabled(ready and self.has_text_selection())
        self.count_label.setText(f"저장 {len(self.page_saved_masks())} · 작성 {self.draft_count()}"+(f" ({len(self.draft_page_ids())}페이지)" if self.draft_count() else ""))
        deleting=self.view.mode=="delete"
        self.delete_mode_btn.setEnabled(ready and (bool(self.page_saved_masks()) or deleting))
        self.delete_mode_btn.setChecked(deleting)
        self.delete_mode_btn.setText("삭제 모드 종료 (D)" if deleting else "저장 마스크 삭제 (D)")
        self.delete_mode_btn.setStyleSheet("background:#b3261e;color:white;" if deleting else "")
        pen_mode=self.view.mode in ("pen","erase","cover")
        self.pen_btn.setEnabled(ready);self.pen_btn.setChecked(pen_mode)
        self.pen_btn.setText("펜 종료 (P)" if self.view.mode=="pen" else "펜 (P)")
        self.pen_panel.setVisible(pen_mode)
        self.eraser_btn.setChecked(self.view.mode=="erase")
        self.cover_btn.setChecked(self.view.mode=="cover")
        self.cover_reveal_btn.setChecked(self.covers_revealed)
        self.cover_reveal_btn.setText("가림막 전체 다시 가리기 (Shift+W)" if self.covers_revealed else "가림막 전체 공개 (Shift+W)")
        self.continuous_scroll.setEnabled(not self.loading)
        self.pen_undo_btn.setText("현재 작업 되돌리기 (⌘Z)")
        self.pen_undo_btn.setEnabled(ready and self.can_undo())
        self.pen_clear_btn.setEnabled(ready and bool(self.page_ink()))
        for widget in (self.pen_color,self.pen_width,self.eraser_btn,self.cover_btn,self.cover_reveal_btn):widget.setEnabled(ready)
        editing=self.view.mode=="underline" or bool(self.draft_count()) and self.view.mode in ("pan","hand")
        self.mark_btn.setText("글자 선택 종료 (Enter)" if self.view.mode=="text" else "펜 모드 종료 (Enter)" if pen_mode else "삭제 모드 종료 (Enter)" if deleting else "카드 저장 (Enter)" if editing else "카드 추가 (Enter)")
        self.pan_btn.setVisible(editing); self.undo_btn.setVisible(editing or self.can_undo()); self.clear_btn.setVisible(editing)
        self.tape_combo.setVisible(editing); self.tape_combo.setEnabled(ready and editing)
        self.mark_btn.setEnabled(ready and (not editing or (bool(self.draft_count()) and self.deck.currentData() is not None)))
        self.mark_btn.setStyleSheet("background:#1763b6;color:white;padding:5px 12px;border-radius:5px;" if editing and self.draft_count() else "")
        if self.path:
            scope="문제 영역" if self.crop else "전체 페이지"
            self.doc_label.setText(f"{Path(self.path).name}\n{self.page+1}페이지 · {scope}")
        self._sync_top_tools()

    def save_card(self):
        if self.loading:return
        if not self.mw.col or Path(self.mw.pm.profileFolder())!=self.profile:
            QMessageBox.warning(self,"프로필 변경","Anki 프로필이 변경되었습니다. 창을 다시 열어 주세요.");return
        if not self.refresh_decks():return
        if not self.save_btn.isEnabled():
            if self.draft_count() and self.deck.currentData() is None:self.status("저장할 덱을 다시 선택하세요. 작성 중인 마스크는 유지됩니다.")
            return
        self.loading=True
        self.update_controls()
        try:
            pages=self.draft_page_ids()
            if not pages:return
            label=page_label(pages)
            draft_by_page={p:list(self.draft_marks(p)) for p in pages}
            if len(pages)==1:
                page=pages[0]
                crop=self.crop if page==self.page else None
                if page==self.page:
                    self.ensure_full_image();image=self.image
                    previous=[context_mark(m) for m in self.page_saved_masks()]
                    w,h=self.original.width(),self.original.height()
                else:
                    image=self.as_image(self.backend.render(page))
                    w,h=image.width(),image.height()
                    previous=[context_mark(m) for m in self.saved_masks.get(str(page),[])]
                targets=draft_by_page[page]
                pen=ink_html(self.ink.get(str(page),[]),crop,w,h)
                new_page_masks={page:[mark_to_page(m,crop,w,h) for m in targets]}
                source=f"{Path(self.path).name} · p. {page+1}"+(" · 문제 영역" if crop else "")
            else:
                if self.crop is not None:raise RuntimeError("문제 영역 카드에서는 여러 페이지를 결합할 수 없습니다.")
                # Bound allocation before fetching full-resolution images.
                sizes=page_pixel_sizes(self.backend)
                stack_layout([sizes[p] for p in pages])
                images=[]
                for p in pages:
                    self.status(f"카드 이미지 렌더링 · {p+1}페이지 / {label}")
                    if p==self.image_page and self.original is not None:
                        images.append(self.original)
                    else:images.append(self.as_image(self.backend.render(p)))
                image,previous,targets,pen=compose_pages(images,
                    [self.saved_masks.get(str(p),[]) for p in pages],
                    [draft_by_page[p] for p in pages],
                    [self.ink.get(str(p),[]) for p in pages])
                new_page_masks=draft_by_page
                source=f"{Path(self.path).name} · pp. {label}"
            b=QBuffer();b.open(QIODevice.OpenModeFlag.WriteOnly)
            if not image.save(b,"PNG"):raise RuntimeError("PNG 인코딩 실패")
            png=bytes(b.data());b.close()
            nid,filename=create_card(self.mw.col,self.deck.currentData(),png,previous+targets,self.prompt.text(),
                                      self.answer.toPlainText(),source,True,pen)
            count=len(targets)
            # Persist each original page's own coordinates, never stacked coordinates.
            for p in pages:
                for m in draft_by_page[p]:
                    k=self.view.mask_key(m,False,p)
                    if k in self.mask_click_overrides:
                        self.mask_click_overrides.discard(k)
                        self.mask_click_overrides.add(self.view.mask_key(m,True,p))
                self.saved_masks.setdefault(str(p),[]).extend(new_page_masks[p])
            self.discard_committed_draft_history()
            self.saved_count+=1;self.reset_draft();self.set_mode("hand" if self.view.mode=="hand" else "pan");self.view.redraw_marks()
            self.status(f"카드 저장 완료 · {label}페이지 · 신규 {count}개 · 이전 {len(previous)}개 · 노트 {nid}")
            self.log(f"note_id={nid} | media={filename} | new_masks={count} | context_masks={len(previous)} | pages={label}")
            # Collection write succeeded even if the main window refresh fails.
            try:self.mw.reset()
            except Exception:self.log("Anki 화면 갱신 실패 (카드는 저장됨):\n"+traceback.format_exc())
        except Exception:self.fail("카드 저장 실패")
        finally:
            self.loading=False;self.update_controls();self.persist()

    def closeEvent(self,event):
        if self.loading:
            event.ignore(); return
        self.persist()
        # The retained window can be reopened with its current document.
        super().closeEvent(event)

    def release(self):
        QApplication.instance().removeEventFilter(self)
        self.view.render_timer.stop()
        if self.backend:
            self.backend.close()
            self.backend=None
