"""Single-card excerpt reader, independent of the regular PDF session."""
from __future__ import annotations
import json, math, re, traceback
from pathlib import Path
from urllib.parse import unquote
from aqt.qt import (Qt, QImage, QPainter, QPainterPath, QPen, QColor, QBrush, QBuffer, QIODevice, QWidget,
                    QHBoxLayout, QLabel, QMessageBox, QPushButton, QGraphicsItem, QInputDialog)
from .ui import ReaderWindow
from .core import MODEL, VERSION, crop_pixels, valid_rect, REVIEW_SCRIPT_V1116
from .excerpt_core import CardMarkup, coverage, inherited_masks, region_html, intersect
from .anki_store import create_excerpt_card, remove_excerpt_region

class SingleImage:
    count=1
    def close(self):pass
    def extract_text(self,page,rect):return ""

def card_image(col,note,markup):
    if len(markup.images)!=1:
        raise ValueError("PDF 밑줄 카드의 단일 원본 이미지가 필요합니다.")
    name=unquote(markup.images[0])
    if not name or name!=Path(name).name or "/" in name or "\\" in name or ":" in name:
        raise ValueError("지원하지 않는 카드 미디어 경로")
    file=Path(col.media.dir())/name
    image=QImage(str(file))
    if image.isNull():raise RuntimeError(f"원본 카드 이미지 읽기 실패: {name}\n미디어 동기화를 확인하세요.")
    # Original pen strokes are visual content of the source card. Render only
    # the add-on's known SVG path format, never arbitrary embedded scripts.
    if markup.ink:
        image=image.convertToFormat(QImage.Format.Format_ARGB32)
        painter=QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing,True)
        try:
            for svg in markup.ink:
                try:x,y,w,h=map(float,svg["viewbox"].split())
                except (ValueError,TypeError):continue
                if not all(math.isfinite(v) for v in (x,y,w,h)) or w<=0 or h<=0:continue
                painter.save()
                painter.scale(image.width()/w,image.height()/h);painter.translate(-x,-y)
                for a in svg["paths"]:
                    d=a.get("d","")
                    if not re.fullmatch(r"[ML0-9.\-\s]+",d):continue
                    nums=re.findall(r"-?\d+(?:\.\d+)?",d)
                    if len(nums)<2 or len(nums)%2:continue
                    try:
                        points=list(map(float,nums));thickness=float(a.get("stroke-width","0"))
                        color=QColor(a.get("stroke",""))
                    except ValueError:continue
                    if not color.isValid() or not 0<thickness<=max(w,h) or not all(math.isfinite(v) for v in points):continue
                    path=QPainterPath();path.moveTo(*points[:2])
                    for i in range(2,len(points),2):path.lineTo(*points[i:i+2])
                    pen=QPen(color);pen.setWidthF(thickness);pen.setCapStyle(Qt.PenCapStyle.RoundCap);pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                    painter.setPen(pen);painter.drawPath(path)
                painter.restore()
        finally:painter.end()
    return image

class ExcerptReader(ReaderWindow):
    def __init__(self,mw,card):
        note=mw.col.get_note(int(card.nid))
        if note.note_type().get("name")!=MODEL:raise ValueError("PDF 밑줄 카드에서만 발췌할 수 있습니다.")
        self.parent_nid=int(note.id);self.parent_cid=int(card.id)
        self.parent_image=note["Image"];self.parent_uid=note["CardID"]
        self.markup=CardMarkup(note["Image"],note["Marks"])
        image=card_image(mw.col,note,self.markup)
        self.source_collection=mw.col
        self._excerpt_ready=False;self.overlap_allowed=False
        super().__init__(mw)
        self.setWindowTitle(f"카드 발췌 리더 | {VERSION} · 원본 {self.parent_nid}")
        self.path=f"발췌 원본 카드 {self.parent_nid}"
        self.backend=SingleImage();self.original=image;self.image=image;self.image_page=0
        self.continuous_scroll.blockSignals(True);self.continuous_scroll.setChecked(False);self.continuous_scroll.blockSignals(False)
        self.setAcceptDrops(False);self.view.setAcceptDrops(False);self.view.viewport().setAcceptDrops(False)
        for widget in (self.open_btn,self.recent,self.recent_btn,self.page_spin,self.prev_btn,self.next_btn,self.page_label,self.continuous_scroll,self.delete_mode_btn):
            widget.hide()
        deck=int(getattr(card,"odid",0) or card.did);idx=self.deck.findData(deck)
        if idx>=0:self.deck.setCurrentIndex(idx)
        self.pick_btn.hide()
        bar=QWidget(self.centralWidget());row=QHBoxLayout(bar);row.setContentsMargins(0,2,0,2)
        self.excerpt_hint=QLabel();self.excerpt_hint.setWordWrap(True);row.addWidget(self.excerpt_hint,1)
        self.excerpt_manage=QPushButton("발췌 표시 관리");self.excerpt_manage.clicked.connect(self.manage_regions);row.addWidget(self.excerpt_manage)
        self.excerpt_reset=QPushButton("영역 다시 지정");self.excerpt_reset.clicked.connect(self.start_crop);row.addWidget(self.excerpt_reset)
        self.excerpt_save=QPushButton("발췌 카드 저장 (Enter)");self.excerpt_save.clicked.connect(self.card_action);row.addWidget(self.excerpt_save)
        self.excerpt_save.setStyleSheet("QPushButton:enabled{background:#1763b6;color:white;padding:7px 12px;border-radius:5px;}")
        self.centralWidget().layout().addWidget(bar)
        self._excerpt_ready=True
        self.set_mode("crop");self.render_display()
        self.status("원본 이미지 · 파란 점선은 이미 발췌된 영역 · 새로 발췌할 범위를 드래그하세요.")
        self.log(f"발췌 리더 · parent_nid={self.parent_nid} · parent_cid={self.parent_cid} · image={image.width()}x{image.height()}")
    # Excerpts never contaminate PDF state, recent PDFs or reader-only covers.
    def persist(self):pass
    def schedule_persist(self,*_):pass
    def choose_pdf(self):self.status("발췌 리더는 현재 카드의 이미지만 사용합니다.")
    def open_recent(self):self.choose_pdf()
    def open_path(self,path):self.choose_pdf()
    def dragEnterEvent(self,e):e.ignore()
    def dragMoveEvent(self,e):e.ignore()
    def dropEvent(self,e):e.ignore()
    def continuous_changed(self,enabled):
        self.continuous_scroll.blockSignals(True);self.continuous_scroll.setChecked(False);self.continuous_scroll.blockSignals(False)
    def toggle_continuous(self):self.status("발췌 리더는 한 장의 카드 이미지를 사용합니다.")
    def change_page(self,page):pass
    def page_saved_entries(self):return []
    def select_mode_for_stage(self):
        self.set_mode("crop" if self.crop is None else "underline")
    def selection_mode(self):
        if self.crop is None:self.set_mode("crop")
        else:super().selection_mode()
    def draw_excerpt_regions(self):
        if not self.view.pix:return []
        items=[]
        # Draw persisted parent regions even when crop mode suppresses masks.
        for region in self.markup.regions:
            rect=region["rect"]
            if self.crop is not None:continue
            r=self.view.scene_rect(rect)
            pen=QPen(QColor("#238fc2"));pen.setStyle(Qt.PenStyle.DashLine);pen.setWidthF(2);pen.setCosmetic(True)
            color=QColor("#d1ebfc");color.setAlpha(65)
            it=self.view.scene_obj.addRect(r,pen,QBrush(color));it.setZValue(6);items.append(it)
            it.setToolTip(f"발췌 {region['index']} 완료 · 노트 {region['child_nid']}")
            label=self.view.scene_obj.addSimpleText(f"발췌 {region['index']} 완료")
            label.setBrush(QBrush(QColor("#12608d")))
            label.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations,True)
            label.setPos(r.topLeft());label.setZValue(7);items.append(label)
        return items
    def start_crop(self):
        if not self._excerpt_ready or self.loading:return
        if not self.confirm_discard("발췌 영역을 새로 지정"):return
        self.reset_draft();self.crop=None;self.ink={};self.reader_covers={}
        self.undo_history=[];self.overlap_allowed=False
        self.set_mode("crop");self.render_display()
        self.status("새로 발췌할 범위를 드래그 · 파란 점선은 기존 발췌 영역")
    def reset_crop(self):self.start_crop()
    def apply_crop(self,r):
        if self.crop is not None or not valid_rect(r):return
        # Use the exact pixel bounds of the actual crop in both source marker
        # and geometry conversion.
        w,h=self.original.width(),self.original.height()
        x,y,cw,ch=crop_pixels(r,w,h)
        rect=[x/w,y/h,cw/w,ch/h]
        # Avoid a one-pixel floating-point rounding drift by retaining the
        # original selection for pixel operations and the canonical pixel
        # bounds for metadata.
        regions=[e["rect"] for e in self.markup.regions]
        overlap=coverage(rect,regions)
        if overlap>=.99999:
            self.status("이미 발췌된 영역입니다. 다른 영역을 지정하세요.");return
        self.overlap_allowed=False
        if overlap>1e-6:
            yes=QMessageBox.question(self,"발췌 영역 중복",f"선택 영역의 {overlap:.0%}가 기존 발췌 영역과 겹칩니다. 그래도 새 카드로 만들까요?",
                QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
            if yes!=QMessageBox.StandardButton.Yes:return
            self.overlap_allowed=True
        self.remember_draft("발췌 영역 지정")
        self.crop=list(r);self.marks=inherited_masks(self.markup.masks,r,regions,w,h)
        self.reveal_all_masks.blockSignals(True);self.reveal_all_masks.setChecked(False);self.reveal_all_masks.blockSignals(False)
        self.mask_click_overrides.clear()
        self.set_mode("underline");self.render_display()
        self.status(f"발췌 범위 지정 · 기존 마스크 {len(self.marks)}개 가져옴 · 필요한 마스크를 추가하거나 지운 후 Enter")
    def undo_entry(self,index):
        super().undo_entry(index)
        if self.crop is None and self.view.mode!="crop":self.set_mode("crop")
    def delete_excerpt_mask(self,key):
        for i in range(len(self.marks)-1,-1,-1):
            if self.view.mask_key(self.marks[i],False,self.page)==key:
                self.remember_draft("발췌 마스크 삭제")
                self.marks.pop(i);self.mask_click_overrides.discard(key)
                self.view.redraw_marks();self.update_controls();return
    def manage_regions(self):
        if self.loading or self.crop is not None or not self.markup.regions:return
        labels=[f"발췌 {e['index']} · 새 노트 {e['child_nid']}" for e in self.markup.regions]
        text,ok=QInputDialog.getItem(self,"발췌 표시 관리","원본에서 다시 복습할 영역을 선택하세요.",labels,0,False)
        if not ok:return
        entry=self.markup.regions[labels.index(text)]
        yes=QMessageBox.question(self,"발췌 표시 해제","원본에서 이 영역을 다시 복습합니다. 이미 만든 발췌 카드와 학습 기록은 삭제하지 않습니다. 계속할까요?",
            QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
        if yes!=QMessageBox.StandardButton.Yes:return
        try:
            if self.mw.col is not self.source_collection:raise RuntimeError("프로필이 변경되었습니다.")
            self.markup.regions=remove_excerpt_region(self.mw.col,self.parent_nid,entry["child_nid"])
            self.view.redraw_marks();self.update_controls()
            self.status(f"발췌 {entry['index']} 표시 해제 · 원본 복습 복원")
            self.refresh_review()
        except Exception:self.fail("발췌 표시 해제 실패")
    def excerpt_menu_state(self):
        if self.crop is None:return ("발췌 영역 지정 · 드래그",True)
        return ("발췌 카드 저장 (Enter)",bool(self.marks) and self.deck.currentData() is not None and not self.loading)
    def context_card_action(self):self.card_action()
    def card_action(self):
        if self.loading:return
        if self.crop is None:
            self.set_mode("crop");self.status("발췌할 범위를 먼저 드래그하세요.");return
        if not self.marks:
            self.set_mode("underline");self.status("발췌 카드의 마스크를 먼저 드래그해 지정하세요.");return
        self.save_card()
    def cancel_card(self):self.start_crop()
    def escape(self):
        if self.crop is not None and self.view.mode in ("underline","crop"):self.start_crop()
        elif self.crop is None:
            if self.view.mode!="crop":self.set_mode("crop")
            elif self.isFullScreen():self.toggle_full()
        else:super().escape()
    def update_controls(self):
        super().update_controls()
        if not self._excerpt_ready:return
        self.continuous_scroll.setEnabled(False)
        self.delete_mode_btn.setEnabled(False)
        label,enabled=self.excerpt_menu_state()
        self.mark_btn.setText(label);self.mark_btn.setEnabled(enabled)
        self.excerpt_save.setEnabled(self.crop is not None and enabled)
        self.excerpt_reset.setEnabled(self.crop is not None and not self.loading)
        self.excerpt_manage.setEnabled(self.crop is None and bool(self.markup.regions) and not self.loading)
        self.excerpt_hint.setText(
            f"1. 발췌할 영역을 드래그하세요.  기존 발췌 {len(self.markup.regions)}곳"
            if self.crop is None else f"2. 마스크 {len(self.marks)}개 · 추가/정리 후 발췌 카드 저장 (Enter)")
    def save_card(self):
        if self.loading or self.crop is None or not self.marks:return
        if self.mw.col is not self.source_collection or Path(self.mw.pm.profileFolder())!=self.profile:
            QMessageBox.warning(self,"발췌 불가","Anki 프로필이 변경되었습니다.");return
        if not self.refresh_decks() or self.deck.currentData() is None:
            self.status("발췌 카드를 저장할 덱을 선택하세요.");return
        self.loading=True;self.update_controls()
        try:
            self.ensure_full_image()
            b=QBuffer();b.open(QIODevice.OpenModeFlag.WriteOnly)
            if not self.image.save(b,"PNG"):raise RuntimeError("발췌 이미지 PNG 인코딩 실패")
            png=bytes(b.data());b.close()
            w,h=self.original.width(),self.original.height();x,y,cw,ch=crop_pixels(self.crop,w,h)
            rect=[x/w,y/h,cw/w,ch/h]
            from .core import ink_html
            nid,filename,index=create_excerpt_card(self.mw.col,self.parent_nid,self.parent_image,self.parent_uid,
                self.deck.currentData(),png,list(self.marks),rect,
                ink_html(self.page_ink(),self.crop,w,h),self.overlap_allowed)
            self.log(f"발췌 저장 · parent_nid={self.parent_nid} · child_nid={nid} · index={index} · media={filename}")
            self.markup.regions.append(dict(rect=rect,child_nid=nid,index=index))
            self.reset_draft();self.crop=None;self.ink={};self.reader_covers={};self.undo_history=[];self.overlap_allowed=False
            self.set_mode("crop");self.render_display()
            self.status(f"발췌 {index} 저장 완료 · 원본에 위치 기록 · 새 노트 {nid}")
            try:self.refresh_review()
            except Exception:self.log("현재 복습 화면의 즉시 표시 갱신 실패 (노트 저장 완료):\n"+traceback.format_exc())
        except Exception:self.fail("발췌 카드 저장 실패")
        finally:self.loading=False;self.update_controls()
    def refresh_review(self):
        reviewer=getattr(self.mw,"reviewer",None);card=getattr(reviewer,"card",None)
        if getattr(self.mw,"state",None)!="review" or card is None or int(card.id)!=self.parent_cid:return
        # Anki's Card can cache Note; refresh cached content before later
        # question/answer rendering without changing card scheduling.
        if hasattr(card,"_note"):card._note=self.mw.col.get_note(self.parent_nid)
        markers="".join(region_html(e["rect"],e["child_nid"],e["index"]) for e in self.markup.regions)
        script=REVIEW_SCRIPT_V1116.strip().removeprefix("<script>").removesuffix("</script>")
        reviewer.web.eval("""(function(){
            var root=document.querySelector(".puc-wrap"),controls=root&&root.previousElementSibling;
            if(!root||!controls||!controls.classList.contains("puc-controls"))return;
            if(typeof window.__pucReviewCleanup==="function")window.__pucReviewCleanup();
            var clean=root.cloneNode(true),c=controls.cloneNode(true);
            clean.querySelectorAll(".puc-mark").forEach(function(m){m.classList.remove("puc-excerpt-delegated");});
            clean.querySelectorAll(".puc-extracted").forEach(function(r){r.remove();});
            clean.querySelector(".puc-overlay").insertAdjacentHTML("beforeend",%s);
            root.replaceWith(clean);controls.replaceWith(c);
        })();\n"""%json.dumps(markers)+script)
    def closeEvent(self,event):
        if self.loading:event.ignore();return
        if self.crop is not None and not self.confirm_discard("발췌 리더를 닫기"):event.ignore();return
        super().closeEvent(event)
        if event.isAccepted():
            self.release()
            callback=getattr(self,"on_closed",None)
            if callback:callback()
