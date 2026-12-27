from aqt import mw, gui_hooks
from aqt.qt import QAction
from aqt.utils import showWarning
import traceback

_window = None
_excerpts = {}

def upgrade_on_profile_open(*args):
    if not mw.col: return
    try:
        from .anki_store import upgrade_existing_model
        upgrade_existing_model(mw.col)
    except Exception:
        showWarning("PDF 카드 복습 템플릿 갱신 오류:\n"+traceback.format_exc())

def open_reader():
    global _window
    if not mw.col:
        showWarning("Anki 프로필을 먼저 열어 주세요.")
        return
    try:
        if _window is None:
            upgrade_on_profile_open()
            from .ui import ReaderWindow
            _window = ReaderWindow(mw)
        if _window.isMinimized(): _window.showNormal()
        else: _window.show()
        _window.raise_()
        _window.activateWindow()
    except Exception:
        showWarning("PDF 밑줄 카드 실행 오류:\n"+traceback.format_exc())

def open_excerpt():
    if not mw.col or getattr(mw,"state",None)!="review":
        showWarning("PDF 밑줄 카드 복습 화면에서 발췌 리더를 열어 주세요.")
        return
    try:
        card=getattr(mw.reviewer,"card",None)
        if card is None:raise RuntimeError("복습 중인 카드가 없습니다.")
        from .core import MODEL
        if card.note().note_type().get("name")!=MODEL:
            showWarning("PDF 밑줄 카드에서만 발췌 리더를 사용할 수 있습니다.")
            return
        key=int(card.nid)
        from .excerpt import ExcerptReader
        win=_excerpts.get(key)
        if win is None:
            win=ExcerptReader(mw,card);_excerpts[key]=win
            from aqt.qt import Qt
            win.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose,True)
            win.on_closed=lambda k=key:_excerpts.pop(k,None)
        if win.isMinimized():win.showNormal()
        else:win.show()
        win.raise_();win.activateWindow()
    except Exception:
        showWarning("발췌 리더 실행 오류:\n"+traceback.format_exc())

def close_reader(*args):
    global _window
    for win in list(_excerpts.values()):
        try:
            # Closing the profile invalidates all source collections.
            win.loading=False;win.crop=None;win.reset_draft()
            win.close()
        except Exception:pass
    _excerpts.clear()
    if _window:
        _window.close()
        _window.release()
        _window.deleteLater()
        _window=None

_action=QAction("PDF 밑줄 카드 만들기…",mw)
_action.triggered.connect(open_reader)
mw.form.menuTools.addAction(_action)
_excerpt_action=QAction("현재 복습 카드 발췌 리더 (Shift+X)…",mw)
_excerpt_action.triggered.connect(open_excerpt)
mw.form.menuTools.addAction(_excerpt_action)
if hasattr(gui_hooks,"profile_will_close"):
    gui_hooks.profile_will_close.append(close_reader)

if hasattr(gui_hooks,"profile_did_open"):
    gui_hooks.profile_did_open.append(upgrade_on_profile_open)

# Add a native deck-home bottom-bar button immediately after Import.
_READER_COMMAND = "puc:open_reader"

def _install_deck_button():
    from aqt.deckbrowser import DeckBrowser
    links = DeckBrowser.drawLinks
    if any(len(row) > 1 and row[1] == _READER_COMMAND for row in links):
        return
    index = next((i + 1 for i, row in enumerate(links)
                  if len(row) > 1 and row[1] == "import"), len(links))
    links.insert(index, ["", _READER_COMMAND, "PDF 리더기"])

def _reader_bridge(handled, message, context):
    if message=="puc:excerpt" and not handled[0] and context is getattr(mw,"reviewer",None):
        open_excerpt()
        return (True,None)
    if message != _READER_COMMAND or handled[0]:
        return handled
    from aqt.deckbrowser import DeckBrowser
    if not (isinstance(context, DeckBrowser) or
            isinstance(getattr(context, "deck_browser", None), DeckBrowser)):
        return handled
    open_reader()
    return (True, None)

try:
    gui_hooks.webview_did_receive_js_message.append(_reader_bridge)
    _install_deck_button()
except Exception:
    showWarning("PDF 리더기 하단 버튼 등록 오류 (도구 메뉴는 계속 사용 가능):\n" + traceback.format_exc())

try:
    from .shortcuts import ReviewerKeys
    _review_keys=ReviewerKeys(mw)
except Exception:
    showWarning("PDF 카드 단축키 등록 오류:\n"+traceback.format_exc())
