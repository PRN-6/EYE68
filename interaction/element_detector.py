"""Native Windows UI Automation element discovery inside the gaze discovery ring.

Scans a circular screen region around the locked virtual cursor on a dedicated COM/UIA
background thread so neither gaze tracking nor UI rendering ever blocks.
"""

from __future__ import annotations

import logging
import math
import os
import sys
import threading
import time
from dataclasses import dataclass
from typing import Callable

logger = logging.getLogger(__name__)

# UIA ControlType IDs considered interactively clickable/focusable.
# Note: Container strips like Tab (50019) and ToolBar (50021) are intentionally excluded
# so only real clickable children (e.g. TabItem, Button) get numbered.
_INTERACTIVE_CONTROL_TYPES = {
    50000: "Button",
    50002: "CheckBox",
    50003: "ComboBox",
    50004: "Edit",
    50005: "Hyperlink",
    50007: "ListItem",
    50011: "MenuItem",
    50013: "RadioButton",
    50016: "Spinner",
    50017: "Slider",
    50018: "TabItem",
    50024: "TreeItem",
    50029: "DataItem",
    50031: "SplitButton",
    50035: "HeaderItem",
}

_CONTAINER_ITEM_TYPES = {50007, 50029}  # ListItem, DataItem

_CONTROL_TYPE_NAMES = {
    50006: "Image",
    50020: "Text",
    50025: "Custom",
    50026: "Group",
    50030: "Document",
    50033: "Pane",
}

# UIA property IDs for batched FindAllBuildCache calls.
_UIA_BOUNDING_RECT_PID = 30001
_UIA_PROCESS_ID_PID = 30002
_UIA_CONTROL_TYPE_PID = 30003
_UIA_NAME_PID = 30005
_UIA_IS_ENABLED_PID = 30010
_UIA_IS_OFFSCREEN_PID = 30022
_UIA_EXPAND_COLLAPSE_PID = 30028
_UIA_INVOKE_PID = 30031
_UIA_SELECTION_ITEM_PID = 30036
_UIA_TOGGLE_PID = 30041
_TREE_SCOPE_DESCENDANTS = 4

# Windows Desktop shell container classes. Bare WorkerW / #32769 / Progman should never
# be passed directly to FindAllBuildCache; resolve the Desktop SysListView32 instead.
_DESKTOP_SHELL_CLASSES = frozenset({"Progman", "WorkerW", "SHELLDLL_DefView", "SysListView32", "#32769"})
_DESKTOP_CONTAINER_CLASSES = frozenset({"Progman", "WorkerW", "SHELLDLL_DefView", "#32769"})
_GA_ROOT = 2


def _find_desktop_listview_hwnd() -> int:
    """Find the active Windows Desktop icon list-view (SysListView32) under Progman or WorkerW."""
    if sys.platform != "win32":
        return 0
    try:
        import win32gui
    except Exception:
        return 0

    try:
        progman = win32gui.FindWindow("Progman", None)
        if progman:
            def_view = win32gui.FindWindowEx(progman, 0, "SHELLDLL_DefView", None)
            if def_view:
                lv = win32gui.FindWindowEx(def_view, 0, "SysListView32", None)
                if lv:
                    return int(lv)
    except Exception:
        pass

    # Fallback for Win10/11 desktop configurations where SHELLDLL_DefView is hosted under WorkerW.
    found: list[int] = []
    visible_found: list[int] = []

    def _enum_cb(hwnd: int, _extra: object) -> bool:
        try:
            cls = win32gui.GetClassName(hwnd)
            if cls in ("WorkerW", "Progman"):
                def_view = win32gui.FindWindowEx(hwnd, 0, "SHELLDLL_DefView", None)
                if def_view:
                    lv = win32gui.FindWindowEx(def_view, 0, "SysListView32", None)
                    if lv:
                        found.append(int(lv))
                        if win32gui.IsWindowVisible(def_view) and win32gui.IsWindowVisible(lv):
                            visible_found.append(int(lv))
        except Exception:
            pass
        return True

    try:
        win32gui.EnumWindows(_enum_cb, None)
    except Exception:
        pass

    if visible_found:
        return visible_found[0]
    return found[0] if found else 0


@dataclass(frozen=True)
class DetectedElement:
    """Screen element detected inside the circular discovery region (physical pixels)."""

    element_id: int
    name: str
    control_type: str
    left: int
    top: int
    right: int
    bottom: int
    distance_px: float

    @property
    def width(self) -> int:
        return max(1, self.right - self.left)

    @property
    def height(self) -> int:
        return max(1, self.bottom - self.top)

    @property
    def center_phys(self) -> tuple[float, float]:
        return (0.5 * (self.left + self.right), 0.5 * (self.top + self.bottom))

    @property
    def label(self) -> str:
        clean = (self.name or "").strip()
        if len(clean) > 28:
            clean = clean[:27] + "…"
        return f"{clean} • {self.control_type}" if clean else self.control_type


def _circle_intersects_rect(cx: float, cy: float, r: float, left: int, top: int, right: int, bottom: int) -> bool:
    nearest_x = min(max(cx, float(left)), float(right))
    nearest_y = min(max(cy, float(top)), float(bottom))
    return math.hypot(cx - nearest_x, cy - nearest_y) <= r


def _rect_iou(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    iw, ih = max(0, ix2 - ix1), max(0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    area_a = max(1, (a[2] - a[0]) * (a[3] - a[1]))
    area_b = max(1, (b[2] - b[0]) * (b[3] - b[1]))
    return inter / float(area_a + area_b - inter)


def _contains_ratio(outer: tuple[int, int, int, int], inner: tuple[int, int, int, int]) -> float:
    """Fraction of ``inner``'s area covered by ``outer``."""
    ix1, iy1 = max(outer[0], inner[0]), max(outer[1], inner[1])
    ix2, iy2 = min(outer[2], inner[2]), min(outer[3], inner[3])
    iw, ih = max(0, ix2 - ix1), max(0, iy2 - iy1)
    inner_area = max(1, (inner[2] - inner[0]) * (inner[3] - inner[1]))
    return (iw * ih) / float(inner_area)


def _rects_intersect(
    a: tuple[int, int, int, int],
    b: tuple[int, int, int, int],
) -> bool:
    return a[2] > b[0] and a[0] < b[2] and a[3] > b[1] and a[1] < b[3]


def _dedupe_and_sort(
    raw_items: list[tuple[str, str, int, int, int, int]],
    cx: float,
    cy: float,
    max_elements: int,
    *,
    pattern_flags: dict[tuple[int, int, int, int, str], bool] | None = None,
    region_filter: Callable[[int, int, int, int], bool] | None = None,
) -> list[DetectedElement]:
    """Deduplicate overlapping boxes, drop wrapper containers, and number in reading order."""
    # Sort smallest area first so inner buttons/links always beat enclosing wrappers.
    ordered = sorted(
        raw_items,
        key=lambda item: (
            (item[4] - item[2]) * (item[5] - item[3]),
            0 if (pattern_flags or {}).get((item[2], item[3], item[4], item[5], item[1]), True) else 1,
            0 if item[0] else 1,
        ),
    )
    kept: list[tuple[str, str, int, int, int, int]] = []
    for cand in ordered:
        name, ctype, l, t, r, b = cand
        rect = (l, t, r, b)
        cand_area = max(1, (r - l) * (b - t))
        ccx, ccy = 0.5 * (l + r), 0.5 * (t + b)
        has_pat = True if pattern_flags is None else bool(pattern_flags.get((l, t, r, b, ctype), False))
        dup = False
        children_inside = 0
        largest_child_area = 0
        for ex in kept:
            er = (ex[2], ex[3], ex[4], ex[5])
            ex_area = max(1, (er[2] - er[0]) * (er[3] - er[1]))
            ecx, ecy = 0.5 * (er[0] + er[2]), 0.5 * (er[1] + er[3])
            if math.hypot(ccx - ecx, ccy - ecy) <= 6.0 or _rect_iou(rect, er) > 0.72:
                dup = True
                break
            # Count smaller already-kept clickable elements sitting inside this candidate.
            if cand_area > ex_area * 1.25 and _contains_ratio(rect, er) >= 0.72:
                children_inside += 1
                if ex_area > largest_child_area:
                    largest_child_area = ex_area
        if dup:
            continue
        # Drop paragraph/bullet-list/panel wrappers enclosing multiple clickable controls
        # (or enclosing a clickable child inside a noticeably larger box).
        if children_inside >= 2:
            continue
        if children_inside == 1:
            if (ctype in ("ListItem", "DataItem") and not has_pat) or (cand_area > largest_child_area * 2.5):
                continue
        # Pattern-less ListItem/DataItem rows that are wide or tall are almost always
        # static Chromium/Electron markdown bullets rather than clickable items.
        # Keep compact named icon tiles (e.g. Windows Desktop icons ~94x107 px).
        if ctype in ("ListItem", "DataItem") and pattern_flags is not None and not has_pat:
            is_compact_icon_tile = (r - l) <= 160 and (b - t) <= 140 and bool(name)
            if not is_compact_icon_tile and ((r - l) > 360 or (b - t) > 46 or not name):
                continue
        kept.append(cand)

    results: list[DetectedElement] = []
    for name, ctype, l, t, r, b in kept:
        if region_filter is not None and not region_filter(l, t, r, b):
            continue
        ecx, ecy = 0.5 * (l + r), 0.5 * (t + b)
        dist = math.hypot(ecx - cx, ecy - cy)
        results.append(
            DetectedElement(
                element_id=0,
                name=name,
                control_type=ctype,
                left=l,
                top=t,
                right=r,
                bottom=b,
                distance_px=dist,
            )
        )
    # Keep the N closest elements to the gaze center, then sort in clean reading order
    # (18 px row bucket matches compact 20 px IDE/browser lines without zigzagging).
    results.sort(key=lambda e: (e.distance_px, e.top, e.left))
    if max_elements > 0:
        results = results[: max(1, int(max_elements))]
    results.sort(key=lambda e: (int(round((0.5 * (e.top + e.bottom)) / 18.0)), e.left))
    return [
        DetectedElement(
            element_id=i + 1,
            name=e.name,
            control_type=e.control_type,
            left=e.left,
            top=e.top,
            right=e.right,
            bottom=e.bottom,
            distance_px=e.distance_px,
        )
        for i, e in enumerate(results)
    ]


class ElementDetector:
    """Background worker discovering interactive Windows UI elements inside a circle."""

    def __init__(self) -> None:
        self._own_pid = os.getpid()
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._pending_req: tuple[
            int,
            float,
            float,
            float,
            int,
            tuple[int, int, int, int] | None,
            Callable[[int, list[DetectedElement]], None],
        ] | None = None
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop,
            name="EYE68-UIADetector",
            daemon=True,
        )
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop_event.set()
        with self._cond:
            self._cond.notify_all()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
            self._thread = None

    def request_scan(
        self,
        request_id: int,
        center_x: float,
        center_y: float,
        radius_px: float,
        max_elements: int,
        callback: Callable[[int, list[DetectedElement]], None],
        clip_rect: tuple[int, int, int, int] | None = None,
    ) -> None:
        """Queue the latest scan request (superseding any unstarted older scan)."""
        self.start()
        with self._cond:
            self._pending_req = (
                int(request_id),
                float(center_x),
                float(center_y),
                float(radius_px),
                int(max_elements),
                clip_rect,
                callback,
            )
            self._cond.notify()

    def _run_loop(self) -> None:
        if sys.platform != "win32":
            return
        try:
            import uiautomation as auto
        except Exception as exc:
            logger.warning("uiautomation unavailable; discovery ring disabled: %s", exc)
            return

        with auto.UIAutomationInitializerInThread():
            while not self._stop_event.is_set():
                with self._cond:
                    while self._pending_req is None and not self._stop_event.is_set():
                        self._cond.wait(timeout=0.25)
                    if self._stop_event.is_set():
                        break
                    req = self._pending_req
                    self._pending_req = None

                if req is None:
                    continue
                req_id, cx, cy, r, max_el, clip_rect, cb = req
                try:
                    elems = self._scan_circle_uia(auto, cx, cy, r, max_el, clip_rect=clip_rect)
                except Exception as exc:
                    logger.debug("UIA scan failed at (%.0f, %.0f): %s", cx, cy, exc)
                    elems = []
                try:
                    cb(req_id, elems)
                except Exception:
                    logger.exception("ElementDetector callback failed")

    @staticmethod
    def _probe_offsets(
        cx: float,
        cy: float,
        radius: float,
        clip_rect: tuple[int, int, int, int] | None,
    ) -> list[tuple[float, float]]:
        if clip_rect is not None:
            cl, ct, cr, cb = clip_rect
            cw, ch = max(1, cr - cl), max(1, cb - ct)
            return [
                (cl + cw * fx - cx, ct + ch * fy - cy)
                for fy in (0.18, 0.50, 0.82)
                for fx in (0.18, 0.50, 0.82)
            ]
        offsets = [(0.0, 0.0)]
        for ang_deg in (0, 90, 180, 270):
            ang = math.radians(ang_deg)
            offsets.append((math.cos(ang) * radius * 0.48, math.sin(ang) * radius * 0.48))
        for ang_deg in (45, 135, 225, 315):
            ang = math.radians(ang_deg)
            offsets.append((math.cos(ang) * radius * 0.80, math.sin(ang) * radius * 0.80))
        return offsets

    def _top_level_window_for(self, ctrl, auto=None) -> object | None:
        # Fast path on Windows: GetAncestor(GA_ROOT) avoids truncating deep Chromium/Electron
        # DOM trees at an arbitrary UIA parent-walk depth.
        if sys.platform == "win32" and auto is not None:
            try:
                hwnd = int(getattr(ctrl, "NativeWindowHandle", 0) or 0)
            except Exception:
                hwnd = 0
            if hwnd:
                try:
                    import win32gui
                    import win32process

                    root_hwnd = int(win32gui.GetAncestor(hwnd, _GA_ROOT) or 0)
                    if root_hwnd:
                        _, root_pid = win32process.GetWindowThreadProcessId(root_hwnd)
                        if int(root_pid) == self._own_pid:
                            return None
                        root_cls = win32gui.GetClassName(root_hwnd) or ""
                        if root_cls == "#32769":
                            return None
                        top = auto.ControlFromHandle(root_hwnd)
                        if top is not None:
                            return top
                except Exception:
                    pass

        cur = ctrl
        for _ in range(64):
            try:
                parent = cur.GetParentControl()
                if parent is None:
                    break
                if parent.ClassName == "#32769":
                    break
                cur = parent
            except Exception:
                break
        try:
            if cur is None or cur.ProcessId == self._own_pid or cur.ClassName == "#32769":
                return None
        except Exception:
            return None
        return cur

    def _scan_windows_batched(
        self,
        auto,
        windows: list[object],
        cx: float,
        cy: float,
        radius: float,
        clip_rect: tuple[int, int, int, int] | None,
        t0: float,
    ) -> tuple[list[tuple[str, str, int, int, int, int]], dict[tuple[int, int, int, int, str], bool], bool]:
        """Single cross-process FindAllBuildCache per window under the circle/cell."""
        ui = auto.uiautomation._AutomationClient.instance().IUIAutomation
        cids = tuple(_INTERACTIVE_CONTROL_TYPES.keys())
        cond_ct = ui.CreatePropertyCondition(_UIA_CONTROL_TYPE_PID, cids[0])
        for cid in cids[1:]:
            cond_ct = ui.CreateOrCondition(cond_ct, ui.CreatePropertyCondition(_UIA_CONTROL_TYPE_PID, cid))
        for pat_pid in (_UIA_INVOKE_PID, _UIA_TOGGLE_PID, _UIA_SELECTION_ITEM_PID, _UIA_EXPAND_COLLAPSE_PID):
            cond_ct = ui.CreateOrCondition(cond_ct, ui.CreatePropertyCondition(pat_pid, True))
        cond_vis = ui.CreateAndCondition(
            ui.CreatePropertyCondition(_UIA_IS_OFFSCREEN_PID, False),
            ui.CreatePropertyCondition(_UIA_IS_ENABLED_PID, True),
        )
        full_cond = ui.CreateAndCondition(cond_ct, cond_vis)

        cache = ui.CreateCacheRequest()
        for pid in (
            _UIA_BOUNDING_RECT_PID,
            _UIA_PROCESS_ID_PID,
            _UIA_CONTROL_TYPE_PID,
            _UIA_NAME_PID,
            _UIA_IS_ENABLED_PID,
            _UIA_IS_OFFSCREEN_PID,
            _UIA_INVOKE_PID,
            _UIA_SELECTION_ITEM_PID,
            _UIA_TOGGLE_PID,
            _UIA_EXPAND_COLLAPSE_PID,
        ):
            cache.AddProperty(pid)

        pad = 40
        padded_clip = (
            (clip_rect[0] - pad, clip_rect[1] - pad, clip_rect[2] + pad, clip_rect[3] + pad)
            if clip_rect is not None
            else None
        )
        raw_items: list[tuple[str, str, int, int, int, int]] = []
        pattern_flags: dict[tuple[int, int, int, int, str], bool] = {}
        any_ok = False

        for win in windows[:3]:
            if (time.perf_counter() - t0) > 0.55:
                break
            try:
                if (win.ClassName or "") == "#32769":
                    continue
            except Exception:
                pass
            try:
                arr = win.Element.FindAllBuildCache(_TREE_SCOPE_DESCENDANTS, full_cond, cache)
            except Exception as exc:
                logger.debug("FindAllBuildCache skipped on window: %s", exc)
                continue
            any_ok = True
            count = arr.Length if arr else 0
            for i in range(count):
                try:
                    el = arr.GetElement(i)
                    if int(el.CachedProcessId) == self._own_pid:
                        continue
                    br = el.CachedBoundingRectangle
                    l, t, r, b = int(br.left), int(br.top), int(br.right), int(br.bottom)
                    w, h = r - l, b - t
                    if w < 8 or h < 8 or w > 1200 or h > 500:
                        continue
                    if padded_clip is not None:
                        if not _rects_intersect((l, t, r, b), padded_clip):
                            continue
                    elif not _circle_intersects_rect(cx, cy, radius + pad, l, t, r, b):
                        continue

                    ct_id = int(el.CachedControlType)
                    name = (el.CachedName or "").strip()
                    has_pat = bool(
                        el.GetCachedPropertyValue(_UIA_INVOKE_PID)
                        or el.GetCachedPropertyValue(_UIA_SELECTION_ITEM_PID)
                        or el.GetCachedPropertyValue(_UIA_TOGGLE_PID)
                        or el.GetCachedPropertyValue(_UIA_EXPAND_COLLAPSE_PID)
                    )
                    ctype = _INTERACTIVE_CONTROL_TYPES.get(ct_id)
                    if ctype is None:
                        # Pattern-only non-standard controls (e.g. web role="button" divs)
                        # must expose an explicit pattern + label and not be huge panes.
                        if not has_pat or not name or (w > 600 and h > 120):
                            continue
                        ctype = _CONTROL_TYPE_NAMES.get(ct_id, "Element")

                    raw_items.append((name, ctype, l, t, r, b))
                    prev = pattern_flags.get((l, t, r, b, ctype), False)
                    pattern_flags[(l, t, r, b, ctype)] = prev or has_pat
                except Exception:
                    continue
        return raw_items, pattern_flags, any_ok

    def _scan_circle_uia(
        self,
        auto,
        cx: float,
        cy: float,
        radius: float,
        max_elements: int,
        clip_rect: tuple[int, int, int, int] | None = None,
    ) -> list[DetectedElement]:
        t0 = time.perf_counter()
        offsets = self._probe_offsets(cx, cy, radius, clip_rect)

        if clip_rect is not None:
            cl, ct, cr, cb = clip_rect

            def in_region(l: int, t: int, r: int, b: int) -> bool:
                # Strict cell ownership: only elements whose center falls inside THIS grid cell
                # get returned and numbered (no bleed from neighboring cells).
                ecx = 0.5 * (l + r)
                ecy = 0.5 * (t + b)
                return cl <= ecx < cr and ct <= ecy < cb
        else:
            def in_region(l: int, t: int, r: int, b: int) -> bool:
                return _circle_intersects_rect(cx, cy, radius, l, t, r, b)

        # Discover the exact top-level window(s) beneath the circle / cell (up to 3).
        top_windows: dict[tuple[int, ...], object] = {}
        hit_controls: list[object] = []
        hit_desktop = False
        desktop_lv_hwnd = 0

        def _get_desktop_lv_hwnd() -> int:
            nonlocal desktop_lv_hwnd
            if desktop_lv_hwnd == 0:
                desktop_lv_hwnd = _find_desktop_listview_hwnd()
            return desktop_lv_hwnd

        for dx, dy in offsets:
            if (time.perf_counter() - t0) > 0.25:
                break
            px, py = int(round(cx + dx)), int(round(cy + dy))
            try:
                ctrl = auto.ControlFromPoint(px, py)
            except Exception:
                continue
            if ctrl is None:
                continue
            try:
                if ctrl.ProcessId == self._own_pid:
                    continue
            except Exception:
                continue
            hit_controls.append(ctrl)
            try:
                ctrl_cls = ctrl.ClassName or ""
            except Exception:
                ctrl_cls = ""
            if ctrl_cls in _DESKTOP_CONTAINER_CLASSES:
                hit_desktop = True
                continue
            top = self._top_level_window_for(ctrl, auto=auto)
            if top is None:
                if ctrl_cls == "SysListView32":
                    lv = _get_desktop_lv_hwnd()
                    try:
                        if lv and int(getattr(ctrl, "NativeWindowHandle", 0) or 0) == lv:
                            hit_desktop = True
                    except Exception:
                        pass
                continue
            try:
                top_cls = top.ClassName or ""
            except Exception:
                top_cls = ""
            if top_cls in _DESKTOP_SHELL_CLASSES:
                hit_desktop = True
                continue
            try:
                rid = tuple(top.GetRuntimeId() or ())
                if rid and rid not in top_windows:
                    top_windows[rid] = top
            except Exception:
                pass

        # Include Windows Desktop SysListView32 directly whenever any probe touched the desktop
        # shell (Progman/WorkerW/SHELLDLL_DefView/#32769) or no app window was found.
        if hit_desktop or not top_windows:
            lv = _get_desktop_lv_hwnd()
            if lv:
                try:
                    lv_ctrl = auto.ControlFromHandle(lv)
                    if lv_ctrl is not None and lv_ctrl.ProcessId != self._own_pid:
                        rid = tuple(lv_ctrl.GetRuntimeId() or ())
                        if rid and rid not in top_windows:
                            top_windows[rid] = lv_ctrl
                except Exception:
                    pass

        # Fast path: single batched FindAllBuildCache per discovered top-level window.
        if top_windows:
            try:
                raw_items, pattern_flags, ok = self._scan_windows_batched(
                    auto,
                    list(top_windows.values()),
                    cx,
                    cy,
                    radius,
                    clip_rect,
                    t0,
                )
                if ok:
                    return _dedupe_and_sort(
                        raw_items,
                        cx,
                        cy,
                        max_elements=max_elements,
                        pattern_flags=pattern_flags,
                        region_filter=in_region,
                    )
            except Exception as exc:
                logger.debug("Batched UIA scan fell back to local BFS: %s", exc)

        # Fallback path: local point probing + bounded BFS for legacy apps.
        raw_items_fb: list[tuple[str, str, int, int, int, int]] = []
        visited_roots: dict[tuple[int, ...], object] = {}

        def consider_control(ctrl) -> bool:
            try:
                if ctrl is None or ctrl.ProcessId == self._own_pid:
                    return False
                if ctrl.IsOffscreen or not ctrl.IsEnabled:
                    return False
                rect = ctrl.BoundingRectangle
                if rect is None:
                    return False
                l, t, r, b = int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)
                w, h = r - l, b - t
                if w < 8 or h < 8 or w > 1200 or h > 500:
                    return False
                if not in_region(l, t, r, b):
                    return False
                ct_id = int(ctrl.ControlType)
                ctype = _INTERACTIVE_CONTROL_TYPES.get(ct_id)
                if ctype is None:
                    name = (ctrl.Name or "").strip()
                    if not name:
                        return False
                    try:
                        if ctrl.GetInvokePattern() is None:
                            return False
                        ctype = ctrl.ControlTypeName.replace("Control", "") or "Element"
                    except Exception:
                        return False
                else:
                    name = (ctrl.Name or "").strip()
                raw_items_fb.append((name, ctype, l, t, r, b))
                return True
            except Exception:
                return False

        for ctrl in hit_controls:
            cur = ctrl
            for _ in range(3):
                if cur is None:
                    break
                if consider_control(cur):
                    break
                try:
                    cur = cur.GetParentControl()
                except Exception:
                    break
            anc = ctrl
            for _ in range(3):
                try:
                    parent = anc.GetParentControl()
                    if parent is None or parent.ProcessId == self._own_pid or parent.ClassName == "#32769":
                        break
                    anc = parent
                except Exception:
                    break
            try:
                rid = tuple(anc.GetRuntimeId() or ())
                if rid and rid not in visited_roots:
                    visited_roots[rid] = anc
            except Exception:
                pass

        nodes_checked = 0
        for root in list(visited_roots.values())[:4]:
            queue = [(root, 0)]
            while queue and nodes_checked < 220 and (time.perf_counter() - t0) < 0.50:
                node, depth = queue.pop(0)
                nodes_checked += 1
                try:
                    rect = node.BoundingRectangle
                    if rect is None:
                        continue
                    l, t, r, b = int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)
                    if clip_rect is not None:
                        pad = 24
                        if not _rects_intersect((l, t, r, b), (clip_rect[0] - pad, clip_rect[1] - pad, clip_rect[2] + pad, clip_rect[3] + pad)):
                            continue
                    elif not _circle_intersects_rect(cx, cy, radius * 1.15, l, t, r, b):
                        continue
                    consider_control(node)
                    if depth < 5:
                        for child in node.GetChildren()[:60]:
                            queue.append((child, depth + 1))
                except Exception:
                    continue

        return _dedupe_and_sort(raw_items_fb, cx, cy, max_elements=max_elements, region_filter=in_region)
