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
_INTERACTIVE_CONTROL_TYPES = {
    50000: "Button",
    50002: "CheckBox",
    50003: "ComboBox",
    50004: "Edit",
    50005: "Hyperlink",
    50007: "ListItem",
    50011: "MenuItem",
    50013: "RadioButton",
    50018: "TabItem",
    50024: "TreeItem",
    50031: "SplitButton",
    50019: "Tab",
}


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


def _dedupe_and_sort(
    raw_items: list[tuple[str, str, int, int, int, int]],
    cx: float,
    cy: float,
    max_elements: int,
) -> list[DetectedElement]:
    """Deduplicate overlapping boxes and drop wrapper containers enclosing smaller controls."""
    # Sort smallest area first so inner buttons/links win over enclosing containers.
    ordered = sorted(
        raw_items,
        key=lambda item: ((item[4] - item[2]) * (item[5] - item[3]), 0 if item[0] else 1),
    )
    kept: list[tuple[str, str, int, int, int, int]] = []
    for cand in ordered:
        rect = (cand[2], cand[3], cand[4], cand[5])
        cand_area = max(1, (rect[2] - rect[0]) * (rect[3] - rect[1]))
        ccx, ccy = 0.5 * (rect[0] + rect[2]), 0.5 * (rect[1] + rect[3])
        dup = False
        children_inside = 0
        for ex in kept:
            er = (ex[2], ex[3], ex[4], ex[5])
            ex_area = max(1, (er[2] - er[0]) * (er[3] - er[1]))
            ecx, ecy = 0.5 * (er[0] + er[2]), 0.5 * (er[1] + er[3])
            if math.hypot(ccx - ecx, ccy - ecy) <= 10.0 or _rect_iou(rect, er) > 0.72:
                dup = True
                break
            # Count smaller already-kept clickable elements sitting inside this candidate.
            if cand_area > ex_area * 1.35 and _contains_ratio(rect, er) >= 0.80:
                children_inside += 1
        # Drop paragraph/bullet-list wrapper containers that hold multiple clickable items
        # (or a single clickable child inside a much larger > 3x box).
        if not dup and children_inside >= 2:
            continue
        if not dup and children_inside == 1:
            largest_child_area = max(
                (ex[4] - ex[2]) * (ex[5] - ex[3])
                for ex in kept
                if _contains_ratio(rect, (ex[2], ex[3], ex[4], ex[5])) >= 0.80
            )
            if cand_area > largest_child_area * 3.0:
                continue
        if not dup:
            kept.append(cand)

    results: list[DetectedElement] = []
    for name, ctype, l, t, r, b in kept:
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
    results.sort(key=lambda e: (e.distance_px, e.top, e.left))
    results = results[: max(1, int(max_elements))]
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
        self._pending_req: tuple[int, float, float, float, int, Callable[[int, list[DetectedElement]], None]] | None = None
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
                req_id, cx, cy, r, max_el, cb = req
                try:
                    elems = self._scan_circle_uia(auto, cx, cy, r, max_el)
                except Exception as exc:
                    logger.debug("UIA scan failed at (%.0f, %.0f): %s", cx, cy, exc)
                    elems = []
                try:
                    cb(req_id, elems)
                except Exception:
                    logger.exception("ElementDetector callback failed")

    def _scan_circle_uia(
        self,
        auto,
        cx: float,
        cy: float,
        radius: float,
        max_elements: int,
    ) -> list[DetectedElement]:
        t0 = time.perf_counter()
        raw_items: list[tuple[str, str, int, int, int, int]] = []
        visited_roots: dict[tuple[int, ...], object] = {}

        # Compact radial probe grid captures neighboring buttons & finds their container window.
        offsets = [(0.0, 0.0)]
        for ang_deg in (0, 90, 180, 270):
            ang = math.radians(ang_deg)
            offsets.append((math.cos(ang) * radius * 0.48, math.sin(ang) * radius * 0.48))
        for ang_deg in (45, 135, 225, 315):
            ang = math.radians(ang_deg)
            offsets.append((math.cos(ang) * radius * 0.80, math.sin(ang) * radius * 0.80))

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
                if w < 12 or h < 12 or (w > 900 and h > 450):
                    return False
                if not _circle_intersects_rect(cx, cy, radius, l, t, r, b):
                    return False
                ct_id = int(ctrl.ControlType)
                ctype = _INTERACTIVE_CONTROL_TYPES.get(ct_id)
                if ctype is None:
                    # Also accept custom/desktop elements that explicitly advertise InvokePattern.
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
                raw_items.append((name, ctype, l, t, r, b))
                return True
            except Exception:
                return False

        # Probe points directly first (fast!).
        for dx, dy in offsets:
            if (time.perf_counter() - t0) > 0.22:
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

            # Add the hit control itself (or walk up 1-2 parents to find interactive ancestor).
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

            # Save a modest local container ancestor (up to 2 levels) to discover siblings in ring.
            anc = ctrl
            for _ in range(2):
                try:
                    parent = anc.GetParentControl()
                    if parent is None or parent.ProcessId == self._own_pid:
                        break
                    prect = parent.BoundingRectangle
                    if prect and (prect.right - prect.left) <= 1400 and (prect.bottom - prect.top) <= 900:
                        anc = parent
                    else:
                        break
                except Exception:
                    break
            try:
                rid = tuple(anc.GetRuntimeId() or ())
                if rid and rid not in visited_roots:
                    visited_roots[rid] = anc
            except Exception:
                pass

        # BFS bounded walk inside discovered local containers to catch tiny icons/links between probes.
        nodes_checked = 0
        max_nodes = 140
        for root in list(visited_roots.values())[:4]:
            queue = [(root, 0)]
            while queue and nodes_checked < max_nodes and (time.perf_counter() - t0) < 0.28:
                node, depth = queue.pop(0)
                nodes_checked += 1
                try:
                    rect = node.BoundingRectangle
                    if rect is None:
                        continue
                    if not _circle_intersects_rect(
                        cx, cy, radius * 1.1, int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)
                    ):
                        continue
                    consider_control(node)
                    if depth < 4:
                        for child in node.GetChildren()[:40]:
                            queue.append((child, depth + 1))
                except Exception:
                    continue

        return _dedupe_and_sort(raw_items, cx, cy, max_elements=max_elements)
