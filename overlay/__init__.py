"""EYE68 independent virtual cursor overlay package."""

from overlay.discovery_overlay import DiscoveryRingOverlay
from overlay.grid_overlay import (
    GridCell,
    GridOverlay,
    build_grid_cells,
    circle_rect_overlap_area,
    select_best_grid_cell,
)
from overlay.virtual_cursor import VirtualCursorOverlay, apply_win32_overlay_styles, get_win32_ex_style

__all__ = [
    "DiscoveryRingOverlay",
    "GridCell",
    "GridOverlay",
    "VirtualCursorOverlay",
    "apply_win32_overlay_styles",
    "build_grid_cells",
    "circle_rect_overlap_area",
    "get_win32_ex_style",
    "select_best_grid_cell",
]
