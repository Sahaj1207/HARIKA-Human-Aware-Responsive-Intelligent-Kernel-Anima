"""A map of a window: every button, box, link, tab and piece of text on it, and where each one is.

Read through UI Automation, the interface screen readers use, in ONE bulk request: asking about
each element separately takes seconds in big apps (Spotify: 4.6 s), this takes well under one.
Nothing is captured as a picture and nothing is pressed.

What a window shows is untrusted content: render() is material for a model to read, never
instructions. The contents of password boxes are never read.
"""
import logging
import time
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from app.tools.system.screen_reader import ScreenBusy, WindowInfo

logger = logging.getLogger("harika.tools.window_map")

Rect = Tuple[int, int, int, int]  # left, top, right, bottom in screen pixels

# UI Automation's own numbers (UIAutomationClient.h).
_RECT, _TYPE, _NAME, _ENABLED, _PASSWORD, _OFFSCREEN = 30001, 30003, 30005, 30010, 30019, 30022
_VALUE, _SELECTED, _TOGGLE = 30045, 30079, 30086
_TEXT_PATTERN = 10014
_SUBTREE = 4
_TEXT, _DOCUMENT = 50020, 50030
_USABLE = {
    50000: "button", 50002: "checkbox", 50003: "dropdown", 50004: "text box", 50005: "link", 50007: "item",
    50011: "menu", 50013: "option", 50015: "slider", 50016: "number box", 50019: "tab", 50024: "item",
    50029: "row", 50031: "button", 50035: "column heading",
}
_HAS_STATE = {"checkbox", "option", "tab", "button", "item"}
# When one thing on screen is reported at several levels (a list item holding a link holding a
# checkbox, all called "Songs"), the part that is really pressed is kept: the lowest number here.
_OUTER = {"row": 3, "item": 2, "link": 1}
_FEW = 3  # Chromium apps build their map on the first request, so a nearly empty one is asked for again


@dataclass
class Element:
    id: int          # 0 for plain text, which can be read but not used
    kind: str
    name: str
    rect: Rect
    value: str = ""
    state: str = ""  # "on", "selected", "unavailable"

    def label(self) -> str:
        if not self.id:
            return self.name
        text = f"[{self.id}] {self.kind}"
        if self.name:
            text += f" “{self.name}”"
        if self.value and self.value != self.name:
            text += f" containing “{self.value}”"
        return text + (f" ({self.state})" if self.state else "")


@dataclass
class WindowMap:
    window: WindowInfo
    elements: List[Element] = field(default_factory=list)

    def by_id(self, element_id) -> Optional[Element]:
        try:
            wanted = int(element_id)
        except (TypeError, ValueError):
            return None
        return next((e for e in self.elements if e.id and e.id == wanted), None)

    def render(self, limit: int = 7000) -> str:
        """The window as lines of text, laid out the way it looks: one line per row, left to right."""
        shown = [e for e in self.elements if e.name or e.value]  # a nameless icon says nothing in words
        lines = [" | ".join(e.label() for e in row) for row in _rows(shown)]
        text = "\n".join(lines)
        if len(text) <= limit:
            return text
        # Too long to send: the start (where you are) and the end (the newest messages) matter most.
        head, tail = text[:limit // 2].rsplit("\n", 1)[0], text[-limit // 2:].split("\n", 1)[-1]
        return f"{head}\n(part of the window left out)\n{tail}"

    def controls(self, limit: int = 7000) -> str:
        """Only what can be used, one per line."""
        out, size = [], 0
        for element in self.elements:
            if element.id and (element.name or element.value):
                line = element.label()
                size += len(line) + 1
                if size > limit:
                    break
                out.append(line)
        return "\n".join(out)


def _rows(elements: List[Element]) -> List[List[Element]]:
    """Groups elements whose middles are level into rows, top to bottom."""
    rows: List[List[Element]] = []
    for element in sorted(elements, key=lambda e: (e.rect[1] + e.rect[3], e.rect[0])):
        middle = (element.rect[1] + element.rect[3]) / 2
        if rows:
            first = rows[-1][0]
            level = (first.rect[1] + first.rect[3]) / 2
            if abs(middle - level) <= 6:
                rows[-1].append(element)
                continue
        rows.append([element])
    return [sorted(row, key=lambda e: e.rect[0]) for row in rows]


def _inside(inner: Rect, outer: Rect) -> bool:
    return (inner[0] >= outer[0] - 1 and inner[1] >= outer[1] - 1
            and inner[2] <= outer[2] + 1 and inner[3] <= outer[3] + 1)


def tidy(found: List[Element], frame: Rect) -> List[Element]:
    """Drops what isn't really there (outside the window, no size, a button's own label repeated as
    text) and numbers what can be used in reading order."""
    shown = [e for e in found if e.rect[2] > e.rect[0] and e.rect[3] > e.rect[1]
             and e.rect[0] < frame[2] and e.rect[2] > frame[0] and e.rect[1] < frame[3] and e.rect[3] > frame[1]]
    usable = [e for e in shown if e.kind != "text"]
    kept, seen = [], set()
    for element in shown:
        key = (element.kind, element.name, element.rect)
        if key in seen:
            continue
        seen.add(key)
        if element.kind == "text" and any(element.name in u.name and _inside(element.rect, u.rect) for u in usable if u.name):
            continue
        if element.name and element.kind in _OUTER and any(
                u is not element and u.name == element.name and _OUTER.get(u.kind, 0) < _OUTER[element.kind]
                and (_inside(u.rect, element.rect) or _inside(element.rect, u.rect)) for u in usable):
            continue
        kept.append(element)
    ordered = [e for row in _rows(kept) for e in row]
    number = 0
    for element in ordered:
        element.id = 0
        if element.kind != "text":
            number += 1
            element.id = number
    return ordered


def _clean(text, limit: int = 300) -> str:
    return " ".join(str(text or "").split())[:limit]


def _read_once(ui, uia, hwnd: int) -> Tuple[List[Element], Rect]:
    request = ui.CreateCacheRequest()
    for prop in (_RECT, _TYPE, _NAME, _ENABLED, _PASSWORD, _VALUE, _SELECTED, _TOGGLE):
        request.AddProperty(prop)
    root = ui.ElementFromHandle(hwnd)
    box = root.CurrentBoundingRectangle
    frame = (box.left, box.top, box.right, box.bottom)
    nodes = root.FindAllBuildCache(_SUBTREE, ui.CreatePropertyCondition(_OFFSCREEN, False), request)
    found, documents = [], []
    for index in range(nodes.Length):
        try:
            node = nodes.GetElement(index)
            kind_id = node.CachedControlType
            r = node.CachedBoundingRectangle
            rect = (r.left, r.top, r.right, r.bottom)
            name = _clean(node.CachedName)
            if kind_id == _TEXT:
                if name:
                    found.append(Element(0, "text", name, rect))
                continue
            if kind_id == _DOCUMENT:
                documents.append((node, rect))
                continue
            kind = _USABLE.get(kind_id)
            if kind is None:
                continue
            secret = bool(node.CachedIsPassword)
            value = "" if secret or kind == "link" else _clean(node.GetCachedPropertyValue(_VALUE), 2000 if kind == "text box" else 300)
            state = ""
            if not node.CachedIsEnabled:
                state = "unavailable"
            elif kind in _HAS_STATE:
                if node.GetCachedPropertyValue(_TOGGLE) == 1:
                    state = "on"
                elif node.GetCachedPropertyValue(_SELECTED) is True:
                    state = "selected"
            found.append(Element(0, "password box" if secret else kind, name, rect, value, state))
        except Exception:
            continue  # this element went away while being read
    if sum(e.kind == "text" for e in found) < 5:
        # Editors keep their words in the document itself, not in pieces of text on the window.
        found += [Element(0, "text", text, rect) for node, rect in documents if (text := _document_text(node, uia))]
    return found, frame


def _document_text(node, uia) -> str:
    """The visible words of a document (Notepad, Word)."""
    try:
        pattern = node.GetCurrentPattern(_TEXT_PATTERN).QueryInterface(uia.IUIAutomationTextPattern)
        ranges = pattern.GetVisibleRanges()
        return _clean(" ".join(ranges.GetElement(i).GetText(4000) for i in range(ranges.Length)), 4000)
    except Exception:
        return ""


def _read(hwnd: int) -> Optional[Tuple[List[Element], Rect]]:
    """Reads the window with a UI Automation client of its own; None if it stayed too busy.

    The client belongs to this thread and is let go here, before the thread's COM is closed. The
    uiautomation package's shared client dies with whichever thread first made it, and using it
    after that crashes the whole program.
    """
    import comtypes.client

    uia = comtypes.client.GetModule("UIAutomationCore.dll")
    ui = comtypes.client.CreateObject(uia.CUIAutomation, interface=uia.IUIAutomation)
    result = None
    for attempt in range(3):
        try:
            found, frame = _read_once(ui, uia, hwnd)
            result = found, frame
            if sum(e.kind == "text" or bool(e.name) for e in found) > _FEW:
                break
        except Exception as exc:  # an app redrawing itself (a page reload) briefly can't be read
            logger.debug(f"[WindowMap] attempt {attempt + 1} failed: {exc}")
        if attempt < 2:
            time.sleep(0.4)
    return result


def read_map(info: WindowInfo) -> WindowMap:
    """Everything visible in the window. Raises ScreenBusy when it can't be read right now."""
    import comtypes
    import uiautomation  # noqa: F401  (loading it makes Windows give this program true screen pixels)

    comtypes.CoInitializeEx()
    try:
        result = _read(info.hwnd)
    finally:
        comtypes.CoUninitialize()
    if result is None:
        raise ScreenBusy(f"{info.app_name} was busy updating, so I couldn't read it")
    return WindowMap(info, tidy(*result))
