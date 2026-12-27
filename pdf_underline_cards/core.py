"""Pure card geometry, persistence and Anki HTML helpers."""
from __future__ import annotations
import hashlib, html, json, math, os, tempfile, uuid
from pathlib import Path

VERSION = "1.1.18"
MODEL = "PDF Underline Cards"
FIELDS = ["CardID", "Image", "Marks", "Prompt", "Answer", "Source", "Mode"]

def rect_normalize(x1, y1, x2, y2, width, height, line_height=0, minimum=3):
    if width <= 0 or height <= 0:
        raise ValueError("Invalid image dimensions")
    vals = tuple(float(v) for v in (x1,y1,x2,y2,width,height,line_height))
    if not all(math.isfinite(v) for v in vals):
        return None
    x1, x2 = sorted((max(0,min(width,x1)), max(0,min(width,x2))))
    y1, y2 = sorted((max(0,min(height,y1)), max(0,min(height,y2))))
    if line_height and y2-y1 < line_height:
        y1 = max(0,y2-line_height)
        if y2-y1 < minimum:
            y2 = min(height,y1+line_height)
    if x2-x1 < minimum or y2-y1 < minimum:
        return None
    return [x1/width,y1/height,(x2-x1)/width,(y2-y1)/height]

def valid_rect(rect):
    try:
        if len(rect)!=4: return False
        x,y,w,h = map(float,rect)
        return all(math.isfinite(v) for v in (x,y,w,h)) and x>=0 and y>=0 and w>0 and h>0 and x+w<=1.000001 and y+h<=1.000001
    except (TypeError, ValueError, OverflowError):
        return False

def crop_pixels(rect,width,height):
    if rect is None: return (0,0,width,height)
    if not valid_rect(rect): raise ValueError("Invalid crop")
    x,y,w,h = rect
    left=max(0,min(width-1,math.floor(x*width)))
    top=max(0,min(height-1,math.floor(y*height)))
    right=min(width,max(left+1,math.ceil((x+w)*width)))
    bottom=min(height,max(top+1,math.ceil((y+h)*height)))
    return left,top,right-left,bottom-top

# (Korean label, opaque paper color, optional pattern color, pattern type)
TAPES = {
    "yellow": ("노랑", "#ffdf72", None, None),
    "blue": ("하늘", "#86c9fa", None, None),
    "green": ("연두", "#a7e3a8", None, None),
    "pink": ("분홍", "#f4a9c7", None, None),
    "purple": ("보라", "#c7b5f8", None, None),
    "orange": ("주황", "#ffb278", None, None),
    "gray": ("회색", "#c1c8d0", None, None),
    "black": ("검정", "#272b33", None, None),
    "stripe": ("청색 사선", "#a8d5f8", "#428bc5", "stripe"),
    "dot": ("분홍 점무늬", "#ffd2e3", "#e381a6", "dot"),
    "white": ("흰색 · 테두리 없음", "#ffffff", None, None),
}
DEFAULT_TAPE = "yellow"

def tape_key(key):
    return key if isinstance(key, str) and key in TAPES else DEFAULT_TAPE

def mark_parts(mark):
    # Old cards and drafts stored just four normalized coordinates.
    if isinstance(mark, dict):
        rect, key = mark.get("rect"), tape_key(mark.get("tape"))
    else:
        rect, key = mark, DEFAULT_TAPE
    if not valid_rect(rect):
        raise ValueError("Invalid mask coordinates")
    return [float(v) for v in rect], key

def make_mark(rect, key):
    rect, key = mark_parts({"rect": rect, "tape": key})
    return {"rect": rect, "tape": key}

def mark_html(marks):
    result=[]
    for mark in marks:
        (x,y,w,h), key = mark_parts(mark)
        role = "context" if isinstance(mark,dict) and mark.get("role")=="context" else "target"
        result.append('<span class="puc-mark" data-puc-tape="%s" data-puc-role="%s" style="left:%.6f%%;top:%.6f%%;width:%.6f%%;height:%.6f%%"></span>' % (key,role,x*100,y*100,w*100,h*100))
    return "".join(result)

def plain_html(s):
    return html.escape(str(s),quote=True).replace("\n","<br>")

def image_name(png_bytes):
    return "puc_" + hashlib.sha256(png_bytes).hexdigest() + ".png"

def card_values(filename, marks, prompt, answer, source, mask, ink=""):
    if not marks: raise ValueError("At least one underline is required")
    return {
        "CardID": uuid.uuid4().hex,
        "Image": '<img src="' + html.escape(filename,quote=True) + '" alt="PDF">',
        "Marks": ink + mark_html(marks),
        "Prompt": plain_html(prompt),
        "Answer": plain_html(answer),
        "Source": plain_html(source),
        "Mode": "mask",
    }

LEGACY_CSS = """
.card {font-family: -apple-system, BlinkMacSystemFont, Arial, sans-serif; text-align:center; font-size:18px; color:inherit; background:inherit; margin:8px;}
.puc-wrap {position:relative;display:inline-block;width:100%;max-width:1600px;vertical-align:top;line-height:0;overflow:hidden;}
.puc-img img {display:block;width:100%;height:auto;max-width:none;max-height:none;margin:0;}
.puc-overlay {position:absolute;inset:0;pointer-events:none;}
.puc-mark {position:absolute;box-sizing:border-box;border-bottom:3px solid #e94637;background:transparent;}
.puc-front .puc-mark {background:#ffdf72;border:1px solid #b98100;color:transparent;}
.puc-prompt,.puc-answer {margin:12px auto;line-height:1.5;white-space:normal;overflow-wrap:anywhere;}
.puc-source {margin-top:8px;font-size:12px;opacity:.7;overflow-wrap:anywhere;}
"""
def legacy_template(side):
    answer = '{{#Answer}}<div class="puc-answer">{{Answer}}</div>{{/Answer}}' if side=="back" else ""
    return (
        '{{#Prompt}}<div class="puc-prompt">{{Prompt}}</div>{{/Prompt}}'
        + '<div class="puc-wrap puc-' + side + ' {{Mode}}"><div class="puc-img">{{Image}}</div>'
        + '<div class="puc-overlay">{{Marks}}</div></div>'
        + answer + '<div class="puc-source">{{Source}}</div>'
    )

# Append only this namespaced block during model migration so unrelated CSS stays intact.
STYLE_MARKER = "/* PUC interactive masks v1 */"
INTERACTIVE_CSS = STYLE_MARKER + """
.puc-overlay {z-index:2;}
.puc-front .puc-mark {background:#ffdf72;border:1px solid #926b00;pointer-events:auto;cursor:pointer;}
.puc-front .puc-mark.puc-revealed {background:transparent !important;border:0;border-bottom:2px solid #e94637;pointer-events:none;cursor:default;}
.puc-controls {display:flex;flex-wrap:wrap;align-items:center;justify-content:center;gap:8px;margin:4px 0 10px;font-size:13px;}
.puc-controls button {border:1px solid #888;border-radius:6px;padding:5px 10px;font:inherit;cursor:pointer;}
.puc-controls button:disabled {opacity:.45;cursor:default;}
.puc-controls .puc-progress {font-variant-numeric:tabular-nums;}
"""
for key, (_, base, pattern, style) in TAPES.items():
    bg = "background:"+base+";"
    if style == "stripe":
        bg += "background-image:repeating-linear-gradient(135deg,"+base+" 0,"+base+" 8px,"+pattern+" 8px,"+pattern+" 12px);"
    elif style == "dot":
        bg += "background-image:radial-gradient("+pattern+" 2px,"+base+" 2.5px);background-size:12px 12px;"
    INTERACTIVE_CSS += '.puc-front .puc-mark[data-puc-tape="'+key+'"] {'+bg+'border-color:'+ (pattern or "#8a8a8a") +';}\n'
CSS = LEGACY_CSS + INTERACTIVE_CSS

REVIEW_CONTROLS = """
<div class="puc-controls">
<button type="button" data-puc-action="next">다음 공개 (Shift+J)</button>
<button type="button" data-puc-action="all">전체 공개 (Shift+K)</button>
<span class="puc-progress" aria-live="polite"></span>
</div>
"""

# Anki's reviewer reuses a webview. Remove the previous card's global keyboard
# handler and guard against leaving it attached to any unrelated note type.
REVIEW_SCRIPT = r"""
<script>
(function(){
    if (typeof window.__pucReviewCleanup === "function") window.__pucReviewCleanup();
    var root = document.querySelector(".puc-wrap.puc-front");
    if (!root) return;
    var controls = root.previousElementSibling;
    if (!controls || !controls.classList.contains("puc-controls")) return;
    var masks = Array.prototype.slice.call(root.querySelectorAll(".puc-overlay .puc-mark"));
    var nextButton = controls.querySelector('[data-puc-action="next"]');
    var allButton = controls.querySelector('[data-puc-action="all"]');
    var progress = controls.querySelector(".puc-progress");
    function active() {
        return root.isConnected && document.querySelector(".puc-wrap.puc-front") === root;
    }
    function remaining() {
        return masks.filter(function(m){return !m.classList.contains("puc-revealed");});
    }
    function sync() {
        var count = remaining().length;
        progress.textContent = (masks.length-count) + " / " + masks.length;
        nextButton.disabled = allButton.disabled = count === 0;
    }
    function reveal(mask) {
        if (!active() || !mask) return;
        mask.classList.add("puc-revealed");
        mask.setAttribute("aria-hidden","true");
        sync();
    }
    function revealNext() { reveal(remaining()[0]); }
    function revealAll() {
        if (!active()) return;
        remaining().forEach(function(m){
            m.classList.add("puc-revealed");
            m.setAttribute("aria-hidden","true");
        });
        sync();
    }
    masks.forEach(function(mask,i){
        mask.classList.remove("puc-revealed");
        mask.removeAttribute("aria-hidden");
        mask.setAttribute("role","button");
        mask.setAttribute("aria-label","마스크 "+(i+1)+" 공개");
        mask.addEventListener("click",function(e){
            e.preventDefault(); e.stopPropagation(); reveal(mask);
        });
    });
    // Keep Anki's usual Space/Enter answer and rating keys unchanged.
    // Prevent a clicked auxiliary button from stealing the answer key.
    [nextButton,allButton].forEach(function(b){
        b.addEventListener("mousedown",function(e){e.preventDefault();});
    });
    nextButton.addEventListener("click",revealNext);
    allButton.addEventListener("click",revealAll);
    function onKey(e) {
        if (!active() || e.defaultPrevented || !e.shiftKey ||
            e.ctrlKey || e.metaKey || e.altKey || e.repeat) return;
        var t = e.target;
        if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return;
        var key = String(e.key).toLowerCase();
        if (key !== "j" && key !== "k") return;
        e.preventDefault(); e.stopPropagation();
        if (key === "j") revealNext(); else revealAll();
    }
    document.addEventListener("keydown",onKey,true);
    window.__pucReviewCleanup = function(){
        document.removeEventListener("keydown",onKey,true);
        window.__pucReviewCleanup = null;
    };
    sync();
})();
</script>
"""
CLEANUP_SCRIPT = """<script>if (typeof window.__pucReviewCleanup === "function") window.__pucReviewCleanup();</script>"""
def v113_template(side):
    old = legacy_template(side)
    if side == "front":
        return old.replace('<div class="puc-wrap puc-front', REVIEW_CONTROLS+'<div class="puc-wrap puc-front',1)+REVIEW_SCRIPT
    return old+CLEANUP_SCRIPT

# Page coordinates are stored independently of zoom, viewport, and crop.
def mark_to_page(mark, crop, width, height):
    (x,y,w,h), key = mark_parts(mark)
    a,b,c,d = crop_pixels(crop,width,height)
    return make_mark([(a+x*c)/width,(b+y*d)/height,w*c/width,h*d/height],key)

def mark_from_page(mark, crop, width, height):
    (x,y,w,h),key = mark_parts(mark)
    a,b,c,d = crop_pixels(crop,width,height)
    x1,y1=max(x*width,a),max(y*height,b)
    x2,y2=min((x+w)*width,a+c),min((y+h)*height,b+d)
    if x2<=x1 or y2<=y1:return None
    return make_mark([(x1-a)/c,(y1-b)/d,(x2-x1)/c,(y2-y1)/d],key)

def context_mark(mark):
    rect,key=mark_parts(mark)
    return dict(make_mark(rect,key),role="context")

CONTEXT_MARKER = "/* PUC saved mask contexts v1 */"
CONTEXT_CSS = CONTEXT_MARKER + """
.puc-front .puc-mark[data-puc-role="target"] {border:2px solid #db342d;}
.puc-front .puc-mark[data-puc-role="context"],
.puc-back .puc-mark[data-puc-role="context"] {border:2px dashed #126aa4;pointer-events:auto;cursor:pointer;background:#ffdf72;}
"""
for key, (_, base, pattern, style) in TAPES.items():
    bg = "background:"+base+";"
    if style == "stripe":
        bg += "background-image:repeating-linear-gradient(135deg,"+base+" 0,"+base+" 8px,"+pattern+" 8px,"+pattern+" 12px);"
    elif style == "dot":
        bg += "background-image:radial-gradient("+pattern+" 2px,"+base+" 2.5px);background-size:12px 12px;"
    CONTEXT_CSS += '.puc-back .puc-mark[data-puc-role="context"][data-puc-tape="'+key+'"] {'+bg+'}\n'
CONTEXT_CSS += """
.puc-front .puc-mark.puc-revealed,
.puc-back .puc-mark[data-puc-role="context"].puc-revealed {background:transparent !important;border:0;border-bottom:2px solid #e94637;pointer-events:none;cursor:default;}
"""
# The original v1.1.3 script is retained verbatim for safe migration.
CSS += CONTEXT_CSS
REVIEW_SCRIPT_V114 = REVIEW_SCRIPT.replace(
    '.puc-wrap.puc-front', '.puc-wrap').replace(
    'var nextButton = controls.querySelector',
    """var isBack = root.classList.contains("puc-back");
    if (isBack) masks = masks.filter(function(m){return m.getAttribute("data-puc-role")==="context";});
    if (!masks.length) { controls.remove(); return; }
    // Reveal the new card's targets before earlier, contextual masks.
    masks = masks.filter(function(m){return m.getAttribute("data-puc-role")!=="context";})
        .concat(masks.filter(function(m){return m.getAttribute("data-puc-role")==="context";}));
    var nextButton = controls.querySelector""")

def v114_template(side):
    return legacy_template(side).replace('<div class="puc-wrap puc-'+side, REVIEW_CONTROLS+'<div class="puc-wrap puc-'+side,1)+REVIEW_SCRIPT_V114

# v1.1.5: revealed regions remain fully clickable; both card sides can
# conceal or reveal every mask without touching the note fields.
TOGGLE_MARKER = "/* PUC reversible masks v1 */"
TOGGLE_CSS = TOGGLE_MARKER + """
.puc-back .puc-mark.puc-concealed {background:#ffdf72;border:2px solid #db342d;pointer-events:auto;cursor:pointer;}
"""
for key, (_, base, pattern, style) in TAPES.items():
    bg = "background:"+base+";"
    if style == "stripe":
        bg += "background-image:repeating-linear-gradient(135deg,"+base+" 0,"+base+" 8px,"+pattern+" 8px,"+pattern+" 12px);"
    elif style == "dot":
        bg += "background-image:radial-gradient("+pattern+" 2px,"+base+" 2.5px);background-size:12px 12px;"
    TOGGLE_CSS += '.puc-back .puc-mark.puc-concealed[data-puc-tape="'+key+'"] {'+bg+'}\n'
TOGGLE_CSS += """
.puc-back .puc-mark.puc-concealed[data-puc-role="context"] {border:2px dashed #126aa4;}
.puc-front .puc-mark.puc-revealed,
.puc-back .puc-mark.puc-revealed,
.puc-back .puc-mark[data-puc-role="context"].puc-revealed {
    background:transparent !important;border:1px solid #db342d;pointer-events:auto;cursor:pointer;
}
.puc-front .puc-mark[data-puc-role="context"].puc-revealed,
.puc-back .puc-mark[data-puc-role="context"].puc-revealed {border:1px dashed #126aa4;}
.puc-wrap .puc-mark:focus-visible {outline:2px solid #1686cf;outline-offset:1px;}
"""
CSS += TOGGLE_CSS

REVIEW_CONTROLS_V115 = """
<div class="puc-controls">
<button type="button" data-puc-action="next">다음 공개 (Shift+J)</button>
<button type="button" data-puc-action="all">전체 공개 (Shift+K)</button>
<button type="button" data-puc-action="last">직전 다시 가리기 (Shift+L)</button>
<button type="button" data-puc-action="hide">전체 다시 가리기 (Shift+H)</button>
<span class="puc-progress" aria-live="polite"></span>
</div>
"""

REVIEW_SCRIPT_V115 = r"""
<script>
(function(){
    if (typeof window.__pucReviewCleanup === "function") window.__pucReviewCleanup();
    var root = document.querySelector(".puc-wrap");
    if (!root) return;
    var controls = root.previousElementSibling;
    if (!controls || !controls.classList.contains("puc-controls")) return;
    var masks = Array.prototype.slice.call(root.querySelectorAll(".puc-overlay .puc-mark"));
    if (!masks.length) { controls.remove(); return; }
    var isBack = root.classList.contains("puc-back");
    function isContext(mask){return mask.getAttribute("data-puc-role")==="context";}
    // Keep the same target-first reveal order that v1.1.4 used.
    masks = masks.filter(function(m){return !isContext(m);}).concat(masks.filter(isContext));
    var buttons = {};
    ["next","all","last","hide"].forEach(function(action){
        buttons[action]=controls.querySelector('[data-puc-action="'+action+'"]');
    });
    var progress = controls.querySelector(".puc-progress"), history=[];
    function active(){return root.isConnected && document.querySelector(".puc-wrap")===root;}
    function revealed(mask){return mask.classList.contains("puc-revealed");}
    function remaining(){return masks.filter(function(m){return !revealed(m);});}
    function setMask(mask,show){
        mask.classList.toggle("puc-revealed",show);
        mask.classList.toggle("puc-concealed",!show);
        mask.removeAttribute("aria-hidden");
        mask.setAttribute("aria-pressed",show?"true":"false");
        mask.setAttribute("aria-label","마스크 "+(masks.indexOf(mask)+1)+(show?" 다시 가리기":" 공개"));
        mask.title=show?"클릭하여 다시 가리기":"클릭하여 공개";
        history=history.filter(function(m){return m!==mask;});
        if(show)history.push(mask);
    }
    function sync(){
        var count=remaining().length;
        progress.textContent=(masks.length-count)+" / "+masks.length;
        buttons.next.disabled=buttons.all.disabled=count===0;
        buttons.last.disabled=buttons.hide.disabled=count===masks.length;
    }
    function toggle(mask){if(active()&&mask){setMask(mask,!revealed(mask));sync();}}
    function revealNext(){var m=remaining()[0];if(active()&&m){setMask(m,true);sync();}}
    function revealAll(){if(active()){remaining().forEach(function(m){setMask(m,true);});sync();}}
    function hideLast(){
        if(!active())return;
        var mask=history[history.length-1];
        if(mask){setMask(mask,false);sync();}
    }
    function hideAll(){
        if(active()){masks.forEach(function(m){setMask(m,false);});sync();}
    }
    masks.forEach(function(mask){
        // Normal Anki answer reveals this card's targets as before, but the
        // reviewer can now re-cover even those targets on the back.
        setMask(mask,isBack&&!isContext(mask));
        mask.setAttribute("role","button");
        mask.setAttribute("tabindex","0");
        mask.addEventListener("mousedown",function(e){e.preventDefault();});
        mask.addEventListener("click",function(e){e.preventDefault();e.stopPropagation();toggle(mask);});
        mask.addEventListener("keydown",function(e){
            // Tab-focus + Enter activates only the focused mask.
            if(e.key==="Enter" && !e.shiftKey && !e.ctrlKey && !e.metaKey && !e.altKey){
                e.preventDefault();e.stopImmediatePropagation();toggle(mask);
            }
        });
    });
    var actions={next:revealNext,all:revealAll,last:hideLast,hide:hideAll};
    Object.keys(actions).forEach(function(action){
        var b=buttons[action];
        b.addEventListener("mousedown",function(e){e.preventDefault();});
        b.addEventListener("click",actions[action]);
    });
    function onKey(e){
        if(!active()||e.defaultPrevented||!e.shiftKey||e.ctrlKey||e.metaKey||e.altKey||e.repeat)return;
        // Image Mediator owns these keys while its gallery/zoom is open.
        if(document.getElementById("anki-image-mediator-popup")||document.getElementById("anki-image-mediator-zoom"))return;
        var t=e.target;
        if(t&&(t.isContentEditable||/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName)))return;
        var key=String(e.key).toLowerCase();
        var action={j:revealNext,k:revealAll,l:hideLast,h:hideAll}[key];
        if(!action)return;
        e.preventDefault();e.stopPropagation();action();
    }
    document.addEventListener("keydown",onKey,true);
    window.__pucReviewCleanup=function(){
        document.removeEventListener("keydown",onKey,true);
        window.__pucReviewCleanup=null;
    };
    sync();
})();
</script>
"""

def v115_template(side):
    return legacy_template(side).replace('<div class="puc-wrap puc-'+side,REVIEW_CONTROLS_V115+'<div class="puc-wrap puc-'+side,1)+REVIEW_SCRIPT_V115

# v1.1.6: white is a permanent visual exclusion, not a quiz target.
WHITE_INK_MARKER = "/* PUC white exclusions and pen v1 */"
WHITE_INK_CSS = WHITE_INK_MARKER + """
.puc-overlay .puc-ink {position:absolute;inset:0;width:100%;height:100%;overflow:hidden;pointer-events:none;z-index:1;}
.puc-overlay .puc-mark {z-index:2;}
.puc-wrap .puc-overlay .puc-mark[data-puc-tape="white"] {
    background:#fff !important;border:0 !important;outline:none !important;
    box-shadow:none !important;pointer-events:none !important;cursor:default;
    opacity:1 !important;z-index:5;
}
"""
CSS += WHITE_INK_CSS
REVIEW_SCRIPT_V116 = REVIEW_SCRIPT_V115.replace(
    '.puc-overlay .puc-mark"',
    '.puc-overlay .puc-mark:not([data-puc-tape=white])"'
)

def v116_template(side):
    # Exact historical template used by 1.1.6–1.1.9 for migration.
    return legacy_template(side).replace('<div class="puc-wrap puc-'+side,REVIEW_CONTROLS_V115+'<div class="puc-wrap puc-'+side,1)+REVIEW_SCRIPT_V116

# White has the same interaction and reveal order as every other tape.
# Its visual exception is opaque white when closed, and no coloured edges.
# The marker overrides the historical permanent-white CSS above, including
# on existing note types, without affecting user CSS for unrelated elements.
WHITE_REVEAL_MARKER = "/* PUC reversible white masks v1 */"
WHITE_REVEAL_CSS = WHITE_REVEAL_MARKER + """
.puc-wrap .puc-overlay .puc-mark[data-puc-tape="white"] {
    background:#fff !important;border:0 !important;outline:none !important;
    box-shadow:none !important;pointer-events:auto !important;cursor:pointer;
    opacity:1 !important;z-index:5;
}
.puc-wrap .puc-overlay .puc-mark[data-puc-tape="white"].puc-revealed {
    background:transparent !important;
}
"""
CSS += WHITE_REVEAL_CSS

# Keep the historical v115 template unchanged for safe migration.
REVIEW_SCRIPT_V1111 = REVIEW_SCRIPT_V115.replace(
    '    function onKey(e){',
    """    function shortcut(key,target){
        if(!active())return false;
        if(document.getElementById("anki-image-mediator-popup")||document.getElementById("anki-image-mediator-zoom"))return false;
        if(target&&(target.isContentEditable||/^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName)))return false;
        var action={j:revealNext,k:revealAll,l:hideLast,h:hideAll}[String(key).toLowerCase()];
        if(!action)return false;
        action();return true;
    }
    window.__pucReviewShortcut=function(key){return shortcut(key,document.activeElement);};
    function onKey(e){"""
).replace(
    '        var key=String(e.key).toLowerCase();\n        var action={j:revealNext,k:revealAll,l:hideLast,h:hideAll}[key];\n        if(!action)return;\n        e.preventDefault();e.stopPropagation();action();',
    '        var key=/^Key[JKLH]$/.test(e.code||"")?e.code.slice(3):String(e.key).toLowerCase();\n        if(shortcut(key,e.target)){e.preventDefault();e.stopImmediatePropagation();}'
).replace('document.addEventListener("keydown",onKey,true)','window.addEventListener("keydown",onKey,true)').replace(
    'document.removeEventListener("keydown",onKey,true);','window.removeEventListener("keydown",onKey,true);\n        window.__pucReviewShortcut=null;'
)

def v1115_template(side):
    return legacy_template(side).replace('<div class="puc-wrap puc-'+side,REVIEW_CONTROLS_V115+'<div class="puc-wrap puc-'+side,1)+REVIEW_SCRIPT_V1111


EXCERPT_MARKER = "/* PUC linked excerpts v1 */"
EXCERPT_CSS = EXCERPT_MARKER + """
.puc-wrap .puc-overlay .puc-extracted {
    position:absolute;box-sizing:border-box;z-index:8;pointer-events:auto;cursor:pointer;
    background:#e8edf1; border:1px dashed #52758c;color:#24485d;display:flex;align-items:center;
    justify-content:center;overflow:hidden;font-size:clamp(8px,1.25vw,15px);line-height:1.1;
    text-align:center;
}
.puc-wrap .puc-overlay .puc-extracted.puc-extract-open {
    background:transparent;color:transparent;pointer-events:none;
}
.puc-wrap .puc-overlay .puc-extracted.puc-extract-open .puc-extract-label {
    pointer-events:auto;position:absolute;right:0;top:0;background:#e8edf1;color:#24485d;
    font-size:10px;padding:1px 3px;
}
.puc-wrap .puc-overlay .puc-mark.puc-excerpt-delegated {
    visibility:hidden!important;pointer-events:none!important;
}
.puc-excerpt-origin {display:none!important;}
.puc-excerpt-status {color:inherit;font-size:12px;}
"""
CSS += EXCERPT_CSS
REVIEW_CONTROLS_V1116 = REVIEW_CONTROLS_V115.replace(
    '<span class="puc-progress"',
    '<button type="button" data-puc-excerpt-open>발췌 리더 (Shift+X)</button>\n'
    '<button type="button" data-puc-excerpt-toggle hidden>발췌 부분 보기</button>\n'
    '<span class="puc-excerpt-status"></span>\n<span class="puc-progress"'
)
# Keep the old card script intact for exact migrations. Only fully covered
# masks leave the review queue; partial masks remain active.
REVIEW_SCRIPT_V1116 = REVIEW_SCRIPT_V1111.replace(
    '    if (!masks.length) { controls.remove(); return; }',
    r"""    var regions=Array.prototype.slice.call(root.querySelectorAll(".puc-extracted"));
    function bounds(el){
        return ["left","top","width","height"].map(function(k){return parseFloat(el.style[k]);});
    }
    function covered(mask){
        var a=bounds(mask), rects=[], xs=[];
        regions.forEach(function(el){
            var b=bounds(el), x=Math.max(a[0],b[0]), y=Math.max(a[1],b[1]),
                r=Math.min(a[0]+a[2],b[0]+b[2]), t=Math.min(a[1]+a[3],b[1]+b[3]);
            if(r>x&&t>y){rects.push([x,y,r,t]);xs.push(x,r);}
        });
        xs=xs.sort(function(x,y){return x-y;}); var area=0;
        for(var i=1;i<xs.length;i++){
            var l=xs[i-1],r=xs[i];if(r<=l)continue;
            var ranges=rects.filter(function(b){return b[0]<r&&b[2]>l;}).map(function(b){return [b[1],b[3]];});
            ranges.sort(function(a,b){return a[0]-b[0];});
            if(!ranges.length)continue;
            var lo=ranges[0][0],hi=ranges[0][1],len=0;
            ranges.slice(1).forEach(function(b){if(b[0]>hi){len+=hi-lo;lo=b[0];hi=b[1];}else hi=Math.max(hi,b[1]);});
            area+=(r-l)*(len+hi-lo);
        }
        return a[2]>0&&a[3]>0&&area>=a[2]*a[3]*.99999;
    }
    var delegated=0;
    masks=masks.filter(function(m){
        if(!covered(m))return true;
        m.classList.add("puc-excerpt-delegated");delegated++;return false;
    });
    var excerptButton=controls.querySelector("[data-puc-excerpt-open]");
    var excerptToggle=controls.querySelector("[data-puc-excerpt-toggle]");
    var status=controls.querySelector(".puc-excerpt-status");
    var origin=root.querySelector(".puc-excerpt-origin");
    var openExcerpt=function(){if(active()&&typeof pycmd==="function")pycmd("puc:excerpt");};
    excerptButton.addEventListener("click",openExcerpt);
    if(typeof pycmd!=="function")excerptButton.hidden=true;
    function syncExcerpt(){
        excerptToggle.textContent=regions.every(function(r){return r.classList.contains("puc-extract-open");})?"발췌 부분 다시 가리기":"발췌 부분 보기";
    }
    function toggleRegion(r){
        r.classList.toggle("puc-extract-open");r.setAttribute("aria-pressed",r.classList.contains("puc-extract-open")?"true":"false");syncExcerpt();
    }
    regions.forEach(function(r){
        var label=document.createElement("span"); label.className="puc-extract-label";
        label.textContent="발췌 "+r.dataset.pucExcerptIndex+" 완료";
        r.textContent="";r.appendChild(label);r.setAttribute("role","button");r.setAttribute("tabindex","0");
        r.setAttribute("aria-pressed","false");r.title="이미 발췌한 영역 · 클릭하여 공개 / 다시 가리기";
        r.addEventListener("click",function(e){e.preventDefault();e.stopPropagation();toggleRegion(r);});
        r.addEventListener("keydown",function(e){if(e.key==="Enter"){e.preventDefault();e.stopImmediatePropagation();toggleRegion(r);}});
    });
    excerptToggle.hidden=!regions.length;
    excerptToggle.addEventListener("click",function(){
        var show=!regions.every(function(r){return r.classList.contains("puc-extract-open");});
        regions.forEach(function(r){r.classList.toggle("puc-extract-open",show);r.setAttribute("aria-pressed",show?"true":"false");});syncExcerpt();
    });
    status.textContent=(origin?"발췌 카드 · 원본 노트 "+origin.dataset.pucParentNid:"")+
        (regions.length?(origin?" | ":"")+"발췌 완료 "+regions.length+"곳 · 위임 마스크 "+delegated+"개":"");
    syncExcerpt();"""
).replace(
    'var action={j:revealNext,k:revealAll,l:hideLast,h:hideAll}[String(key).toLowerCase()];',
    'var action={j:revealNext,k:revealAll,l:hideLast,h:hideAll,x:openExcerpt}[String(key).toLowerCase()];'
).replace('^Key[JKLH]$', '^Key[JKLHX]$')

def template(side):
    return legacy_template(side).replace('<div class="puc-wrap puc-'+side,REVIEW_CONTROLS_V1116+'<div class="puc-wrap puc-'+side,1)+REVIEW_SCRIPT_V1116

PEN_COLORS = {"black":"#212121","red":"#d82323","blue":"#175acb","green":"#0e8a40","purple":"#7939c7","orange":"#e37511"}
DEFAULT_PEN_COLOR = "red"

def make_stroke(points, color, width):
    """Points and width are normalized to the full PDF page."""
    if color not in PEN_COLORS or not isinstance(points,(list,tuple)) or not 1<=len(points)<=12000:
        raise ValueError("Invalid pen stroke")
    width=float(width)
    if not math.isfinite(width) or not 0.0001<=width<=0.05:
        raise ValueError("Invalid pen width")
    clean=[]
    for point in points:
        x,y=map(float,point)
        if not all(math.isfinite(v) and 0<=v<=1 for v in (x,y)):
            raise ValueError("Invalid pen point")
        if not clean or clean[-1]!=[x,y]:clean.append([x,y])
    return {"points":clean,"color":color,"width":width}

def stroke_pixels(stroke,crop,width,height):
    a,b,c,d=crop_pixels(crop,width,height)
    return [(x*width-a,y*height-b) for x,y in stroke["points"]],stroke["width"]*min(width,height)

def ink_html(strokes,crop,width,height):
    if not strokes:return ""
    _,_,w,h=crop_pixels(crop,width,height)
    paths=[]
    for stroke in strokes:
        points,thickness=stroke_pixels(stroke,crop,width,height)
        if len(points)==1:points.append((points[0][0]+.001,points[0][1]))
        path="M "+" L ".join("%.4f %.4f"%(x,y) for x,y in points)
        paths.append('<path d="%s" fill="none" stroke="%s" stroke-width="%.4f" stroke-linecap="round" stroke-linejoin="round"/>'%(path,PEN_COLORS[stroke["color"]],thickness))
    return '<svg class="puc-ink" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" preserveAspectRatio="none" aria-hidden="true">%s</svg>'%(w,h,"".join(paths))

def stroke_hit(points,x,y,radius):
    if len(points)==1:return math.hypot(x-points[0][0],y-points[0][1])<=radius
    for (ax,ay),(bx,by) in zip(points,points[1:]):
        dx,dy=bx-ax,by-ay
        denom=dx*dx+dy*dy
        t=max(0,min(1,((x-ax)*dx+(y-ay)*dy)/denom)) if denom else 0
        if math.hypot(x-ax-t*dx,y-ay-t*dy)<=radius:return True
    return False

def load_state(path):
    path=Path(path)
    if not path.exists(): return {"recent": [], "docs": {}}
    with path.open(encoding="utf-8") as f: data=json.load(f)
    if not isinstance(data,dict) or not isinstance(data.get("recent"),list) or not isinstance(data.get("docs"),dict):
        raise ValueError("Invalid PDF reader state")
    return data

def save_state(path,data):
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix="state-",suffix=".tmp",dir=path.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as f:
            json.dump(data,f,ensure_ascii=False,indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
