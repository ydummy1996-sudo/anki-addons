"""Window-local key routing before Qt shortcut matching."""
import json, sys, traceback, logging
from aqt.qt import QApplication, QObject, QEvent, Qt, QKeySequence, QWidget, QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox, QComboBox
from .core import MODEL

def number(value):
    return int(getattr(value,"value",value))
M=Qt.KeyboardModifier
SHIFT=number(M.ShiftModifier); CTRL=number(M.ControlModifier)
ALT=number(M.AltModifier); META=number(M.MetaModifier)
KEYS=Qt.Key
MAC_PHYSICAL={0:"A",2:"D",4:"H",8:"C",9:"V",13:"W",14:"E",17:"T",31:"O",15:"R",35:"P",37:"L",38:"J",40:"K",6:"Z",7:"X"}

def key_parts(event):
    key=number(event.key())
    mods=number(event.modifiers()) & (SHIFT|CTRL|ALT|META)
    if sys.platform=="darwin" and not (65<=key<=90) and (127<key<0x01000000 or key==number(KEYS.Key_unknown)):
        letter=MAC_PHYSICAL.get(event.nativeVirtualKey())
        if letter:key=ord(letter)
    if mods&META:mods=(mods&~META)|CTRL
    return key,mods

def combined(sequence):
    value=QKeySequence(sequence)[0]
    return value.toCombined() if hasattr(value,"toCombined") else int(value)

def editable(widget,window):
    while widget is not None and widget is not window:
        if isinstance(widget,(QLineEdit,QTextEdit,QPlainTextEdit,QAbstractSpinBox)):return True
        if isinstance(widget,QComboBox) and widget.isEditable():return True
        widget=widget.parent()
    return False

def in_window(obj,window):
    return isinstance(obj,QWidget) and obj.window() is window

def blocked():
    return QApplication.activePopupWidget() is not None or QApplication.activeModalWidget() is not None

READER_BINDINGS=(
    ("Return","card_action","카드 추가 / 저장"),("Enter","card_action","카드 추가 / 저장"),
    ("Ctrl+Return","card_action","카드 추가 / 저장"),("Ctrl+Enter","card_action","카드 추가 / 저장"),
    ("Ctrl+Alt+2","card_action","카드 추가 / 저장"),("Escape","escape","현재 도구 종료 / 취소"),
    ("Ctrl+Alt+3","cancel_card","카드 작성 취소"),("Ctrl+Alt+1","start_crop","영역 지정"),
    ("Left","previous_page","이전 페이지"),("Right","next_page","다음 페이지"),
    ("Backspace","undo_current_tool","직전 작업 되돌리기"),("Ctrl+Z","undo_current_tool","직전 작업 되돌리기"),
    ("Ctrl+Alt+Backspace","undo_current_tool","직전 작업 되돌리기"),
    ("H","hand_mode","손바닥"),("Ctrl+Alt+H","hand_mode","손바닥"),
    ("R","selection_mode","영역 선택"),("Ctrl+Alt+R","selection_mode","영역 선택"),("V","toggle_reveal","마스크 전체 공개 / 가리기"),("Ctrl+Alt+V","toggle_reveal","마스크 전체 공개 / 가리기"),
    ("D","toggle_delete_mode","저장 마스크 삭제 모드"),("Ctrl+Alt+D","toggle_delete_mode","저장 마스크 삭제 모드"),
    ("Ctrl+Alt+Z","undo_saved_delete","마스크 삭제 되돌리기"),
    ("P","toggle_pen_mode","펜"),("Ctrl+Alt+P","toggle_pen_mode","펜"),
    ("E","toggle_eraser_mode","펜 지우개"),("Ctrl+Alt+E","toggle_eraser_mode","펜 지우개"),
    ("W","toggle_cover_mode","가림막"),("Ctrl+Alt+W","toggle_cover_mode","가림막"),
    ("Shift+W","toggle_covers_revealed","가림막 전체 공개 / 가리기"),
    ("C","toggle_continuous","연속 스크롤"),("Ctrl+Alt+C","toggle_continuous","연속 스크롤"),
    ("T","toggle_text_mode","읽기 모드 (이전 글자 선택 키)"),("Ctrl+Alt+T","toggle_text_mode","읽기 모드"),
    ("Ctrl+C","copy_selection","선택 글자 복사"),("Ctrl+Alt+O","choose_pdf","PDF / HTML 열기"),
    ("F11","toggle_full","전체 화면"),("Ctrl+M","minimize_reader","리더 최소화"),
    ("Ctrl++","zoom_in_key","확대"),("Ctrl+-","zoom_out_key","축소"),
    *[(str(i%10),f"bookmark_{i}",f"북마크 {i}") for i in range(1,11)],
)
BINDINGS={combined(seq):(seq,method,label) for seq,method,label in READER_BINDINGS}
BINDINGS[combined("Ctrl+Shift+=")]=BINDINGS[combined("Ctrl++")]
BINDINGS[combined("Ctrl+=")]=BINDINGS[combined("Ctrl++")]
BINDINGS[combined("Ctrl+Shift++")]=BINDINGS[combined("Ctrl++")]

def route_reader(reader,watched,event):
    typ=event.type()
    if typ not in (QEvent.Type.ShortcutOverride,QEvent.Type.KeyPress):return False
    if not in_window(watched,reader) or not reader.isVisible() or reader.isMinimized() or blocked():return False
    key,mods=key_parts(event)
    binding=BINDINGS.get(key|mods)
    if not binding:return False
    if editable(watched,reader) and not (mods&CTRL and mods&ALT) and binding[1] not in ("minimize_reader","toggle_full"):return False
    event.accept()
    if typ==QEvent.Type.KeyPress and not event.isAutoRepeat():
        seq,method,label=binding
        reader.log(f"단축키 입력 · {seq} → {label} · focus={type(watched).__name__}")
        try:
            if method.startswith("bookmark_"):reader.run_bookmark_slot(int(method.split("_")[1]))
            else:getattr(reader,method)()
        except Exception:reader.log("단축키 실행 실패:\n"+traceback.format_exc());reader.status("단축키 실행 오류 · 진단 로그 확인")
    return True

class ReviewerKeys(QObject):
    def __init__(self,main):
        super().__init__(main);self.main=main
        QApplication.instance().installEventFilter(self)
    def eventFilter(self,watched,event):
        if event.type() not in (QEvent.Type.ShortcutOverride,QEvent.Type.KeyPress):return False
        mw=self.main
        if not in_window(watched,mw) or blocked() or editable(watched,mw) or getattr(mw,"state",None)!="review":return False
        key,mods=key_parts(event)
        if mods!=SHIFT or key not in map(ord,"JKLHX"):return False
        reviewer=getattr(mw,"reviewer",None)
        card=getattr(reviewer,"card",None);web=getattr(reviewer,"web",None)
        if card is None or web is None:return False
        try:
            note_type=card.note_type() if hasattr(card,"note_type") else card.note().note_type()
            if note_type.get("name")!=MODEL:return False
        except Exception:return False
        event.accept()
        if event.type()==QEvent.Type.KeyPress and not event.isAutoRepeat():
            letter=chr(key).lower()
            payload=json.dumps(dict(key=letter.upper(),code="Key"+letter.upper(),shiftKey=True,ctrlKey=False,metaKey=False,altKey=False,repeat=False))
            script="""(function(){var p=%s;var k=%s;
                if(document.getElementById("anki-image-mediator-popup")||document.getElementById("anki-image-mediator-zoom")){
                    if(window.__aimRouteExternalKey)window.__aimRouteExternalKey(p);return;
                }
                if(window.__pucReviewShortcut){window.__pucReviewShortcut(k);return;}
                (document.activeElement||document).dispatchEvent(new KeyboardEvent("keydown",Object.assign({bubbles:true,cancelable:true},p)));
            })();""" % (payload,json.dumps(letter))
            try:web.eval(script)
            except Exception:
                logging.getLogger("pdf_underline_cards").exception("복습 단축키 전달 오류")
                return False
        return True
