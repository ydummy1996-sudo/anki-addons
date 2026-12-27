from __future__ import annotations
from pathlib import Path
from .core import CSS, FIELDS, MODEL, card_values, image_name, template, legacy_template, INTERACTIVE_CSS, STYLE_MARKER, v113_template, CONTEXT_CSS, CONTEXT_MARKER, v114_template, TOGGLE_CSS, TOGGLE_MARKER, v115_template, WHITE_INK_CSS, WHITE_INK_MARKER, v116_template, WHITE_REVEAL_CSS, WHITE_REVEAL_MARKER, EXCERPT_MARKER, EXCERPT_CSS, v1115_template

def upgrade_model(col, m):
    """Migrate the add-on's known templates without touching note content."""
    models=col.models
    if [field["name"] for field in m["flds"]] != FIELDS or len(m["tmpls"])!=1:
        raise RuntimeError(f"기존 노트 유형 '{MODEL}'의 필드 또는 템플릿 수가 변경되어 있습니다.")
    t=m["tmpls"][0]
    changes=False
    for field, side in (("qfmt","front"),("afmt","back")):
        old=t[field]
        new=template(side)
        if old==new: continue
        if old.strip() not in (legacy_template(side).strip(), v113_template(side).strip(), v114_template(side).strip(), v115_template(side).strip(), v116_template(side).strip(), v1115_template(side).strip()):
            raise RuntimeError(f"'{MODEL}'의 {side} 템플릿이 사용자 수정되어 자동 변경하지 않았습니다.")
        changes=True
    css=m.get("css","")
    if any(marker not in css for marker in (STYLE_MARKER,CONTEXT_MARKER,TOGGLE_MARKER,WHITE_INK_MARKER,WHITE_REVEAL_MARKER,EXCERPT_MARKER)): changes=True
    if not changes: return m
    # Verify both templates before mutating the model dictionary.
    import copy
    upgraded=copy.deepcopy(m)
    t=upgraded["tmpls"][0]
    t["qfmt"]=template("front")
    t["afmt"]=template("back")
    css=css.replace(".puc-front.mask .puc-mark", ".puc-front .puc-mark")
    if STYLE_MARKER not in css: css += "\n"+INTERACTIVE_CSS
    if CONTEXT_MARKER not in css: css += "\n"+CONTEXT_CSS
    if TOGGLE_MARKER not in css: css += "\n"+TOGGLE_CSS
    if WHITE_INK_MARKER not in css: css += "\n"+WHITE_INK_CSS
    if WHITE_REVEAL_MARKER not in css: css += "\n"+WHITE_REVEAL_CSS
    if EXCERPT_MARKER not in css: css += "\n"+EXCERPT_CSS
    upgraded["css"]=css
    if hasattr(models,"update_dict"):
        models.update_dict(upgraded)
    else:
        models.save(upgraded)
    return models.by_name(MODEL) or upgraded

def upgrade_existing_model(col):
    m=col.models.by_name(MODEL)
    if m: return upgrade_model(col,m)
    return None

def ensure_model(col):
    models=col.models
    m=models.by_name(MODEL)
    if m: return upgrade_model(col,m)
    m=models.new(MODEL)
    for name in FIELDS:
        models.add_field(m,models.new_field(name))
    t=models.new_template("PDF 밑줄")
    t["qfmt"]=template("front")
    t["afmt"]=template("back")
    models.add_template(m,t)
    m["css"]=CSS
    m["sortf"]=5
    models.add(m)
    return models.by_name(MODEL) or m

def create_card(col,deck_id,png,marks,prompt,answer,source,mask,ink="",metadata="",tags=None):
    if not marks: raise ValueError("밑줄이 없습니다.")
    if col.decks.get(int(deck_id), default=False) is None:
        raise RuntimeError("선택한 덱이 없습니다.")
    # Upgrade the legacy mask selector if needed.
    m=ensure_model(col)
    name=image_name(png)
    # Anki de-duplicates identical media data and may return a different safe filename.
    existing=Path(col.media.dir())/name
    filename=name if existing.is_file() and existing.read_bytes()==png else col.media.write_data(name,png)
    values=card_values(filename,marks,prompt,answer,source,mask,ink)
    values["Marks"]+=metadata
    note=col.new_note(m)
    for key,value in values.items():
        note[key]=value
    note.tags=["PDF_Underline"]+list(tags or [])
    col.add_note(note,int(deck_id))
    return int(note.id),filename


def create_excerpt_card(col,parent_nid,parent_image,parent_uid,deck_id,png,marks,rect,ink="",allow_overlap=False):
    """Commit child first and persist parent region; roll back only the new child
    if updating the parent fails. Existing review scheduling is not changed."""
    from .excerpt_core import CardMarkup, coverage, region_html, origin_html
    from .core import valid_rect
    import html as html_module
    import re
    if not valid_rect(rect):raise ValueError("잘못된 발췌 영역")
    parent=col.get_note(int(parent_nid))
    if parent.note_type().get("name")!=MODEL or parent["Image"]!=parent_image or parent["CardID"]!=parent_uid:
        raise RuntimeError("원본 카드의 이미지 또는 노트 유형이 변경되었습니다. 리더를 다시 열어 주세요.")
    entries=CardMarkup(marks=parent["Marks"]).regions
    overlap=coverage(rect,[x["rect"] for x in entries])
    if overlap>=.99999:raise ValueError("이미 발췌한 영역입니다. 중복 카드 생성이 차단되었습니다.")
    if overlap>1e-6 and not allow_overlap:raise ValueError("기존 발췌 영역과 겹칩니다. 중복 발췌 여부를 확인하세요.")
    index=max([x["index"] for x in entries],default=0)+1
    source=html_module.unescape(re.sub(r"<[^>]*>"," ",parent["Source"])).strip()
    source=f"발췌 {index} · 원본 노트 {int(parent_nid)}"+(" · "+source if source else "")
    nid,filename=create_card(col,deck_id,png,marks,"","",source,True,ink,
                            metadata=origin_html(parent_nid,rect),tags=["PDF_Excerpt"])
    old=parent["Marks"]
    try:
        parent["Marks"]=old+region_html(rect,nid,index)
        if hasattr(col,"update_note"):col.update_note(parent)
        else:parent.flush()
    except Exception as error:
        parent["Marks"]=old
        # If the update reached the DB despite an exception, keep the linked
        # child rather than deleting a valid reference.
        try:
            stored=col.get_note(int(parent_nid))
            if any(r["child_nid"]==nid for r in CardMarkup(marks=stored["Marks"]).regions):
                return nid,filename,index
        except Exception:pass
        try:col.remove_notes([nid])
        except Exception as rollback:
            raise RuntimeError(f"원본 발췌 표기 저장 실패; 새 노트 {nid} 자동 삭제 실패: {rollback}") from error
        raise RuntimeError("원본 발췌 표기 저장 실패; 새 카드는 취소되었습니다.") from error
    return nid,filename,index


def remove_excerpt_region(col,parent_nid,child_nid):
    """Restore review of a region without deleting the child or its history."""
    from .excerpt_core import CardMarkup
    import re
    parent=col.get_note(int(parent_nid))
    if parent.note_type().get("name")!=MODEL:raise ValueError("원본 PDF 노트 유형이 변경되었습니다.")
    before=parent["Marks"]
    def keep(match):
        regions=CardMarkup(marks=match.group(0)).regions
        return "" if any(r["child_nid"]==int(child_nid) for r in regions) else match.group(0)
    after=re.sub(r"<span\b[^>]*>\s*</span\s*>",keep,before,flags=re.I)
    if after==before:raise ValueError("삭제할 발췌 표시를 찾을 수 없습니다.")
    parent["Marks"]=after
    try:
        if hasattr(col,"update_note"):col.update_note(parent)
        else:parent.flush()
    except Exception:
        parent["Marks"]=before;raise
    return CardMarkup(marks=after).regions
