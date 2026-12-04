"""
Contour-based grid detection for the 4x5 ARC Raiders inventory UI.

Slots are detected inside a normalized ROI so positions scale to any
resolution, and contours are used to allow partially visible cells
when the grid is vertically offset ("carousel" effect).
"""

from dataclasses import dataclass
from typing import Iterator, List, Tuple

import cv2
import numpy as np

from .layout import GRID_COLS, GRID_ROWS, stash_ui_scale

# Approximate cell size (square) at reference resolution
REF_CELL_SIZE = 95

# Visibility requirement: at least 80% of cell height visible to count as valid
MIN_VISIBLE_RATIO = 0.8

# How much to shrink inside bounding boxes to avoid borders/bleed
SHRINK_RATIO_X = 0.1
SHRINK_RATIO_Y = 0.1

# Size tolerance when matching contours to expected cell size
CELL_SIZE_TOLERANCE = 0.3

# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Cell:
    """Represents a single grid cell."""

    index: int  # 0..(GRID_ROWS*GRID_COLS-1), row-major
    row: int  # 0..GRID_ROWS-1 (top to bottom)
    col: int  # 0..GRID_COLS-1 (left to right)
    x: int  # top-left x in pixels (window-relative)
    y: int  # top-left y in pixels (window-relative)
    width: int  # visible width
    height: int  # visible height
    safe_bounds: Tuple[int, int, int, int]  # (x1, y1, x2, y2) window-relative

    @property
    def rect(self) -> Tuple[int, int, int, int]:
        """(x, y, w, h) rectangle in pixels."""
        return self.x, self.y, self.width, self.height

    @property
    def safe_rect(self) -> Tuple[int, int, int, int]:
        """Shrunken rectangle inside the cell (x, y, w, h)."""
        x1, y1, x2, y2 = self.safe_bounds
        return x1, y1, x2 - x1, y2 - y1

    @property
    def center(self) -> Tuple[float, float]:
        """
        Center of the safe rectangle in pixels (cx, cy).
        Using the safe rectangle keeps the cursor away from borders.
        """
        x1, y1, x2, y2 = self.safe_bounds
        cx = x1 + (x2 - x1) / 2.0
        cy = y1 + (y2 - y1) / 2.0
        return cx, cy

    @property
    def safe_center(self) -> Tuple[float, float]:
        """Alias for center for readability."""
        return self.center


@dataclass(frozen=True)
class SlotReference:
    """The intended slot as it appeared with the cursor parked and the menu closed."""

    cell: Cell
    unselected: np.ndarray

    @classmethod
    def capture(cls, frame: np.ndarray, cell: Cell) -> "SlotReference":
        x, y, w, h = cell.safe_rect
        return cls(cell, frame[y : y + h, x : x + w].copy())

    def is_highlighted(
        self, frame: np.ndarray, menu: Tuple[int, int, int, int]
    ) -> bool:
        x, y, w, h = self.cell.safe_rect
        tile = frame[y : y + h, x : x + w]
        if not tile.size or tile.shape != self.unselected.shape:
            return False
        mx, my, mw, mh = menu
        # Selected slots use the same ivory as the menu. Count newly lit tile
        # pixels, excluding the menu and its antialiased edge over the slot.
        paper = np.median(frame[my + 2, mx + 4 : mx + mw - 4], axis=0)
        lit = cv2.inRange(tile, paper - 14, paper + 14)
        brighter = cv2.subtract(tile[:, :, 0], self.unselected[:, :, 0]) > 40
        xx, yy = max(x, mx - 4), max(y, my - 4)
        right, bottom = min(x + w, mx + mw + 4), min(y + h, my + mh + 4)
        if xx < right and yy < bottom:
            lit[yy - y : bottom - y, xx - x : right - x] = 0
        return np.count_nonzero((lit != 0) & brighter) >= 0.05 * w * h


# ---------------------------------------------------------------------------
# Grid helper
# ---------------------------------------------------------------------------


class Grid:
    COLS = GRID_COLS
    ROWS = GRID_ROWS

    def __init__(
        self,
        cells: List[Cell],
        roi_rect: Tuple[int, int, int, int],
        window_width: int,
        window_height: int,
    ):
        self._cells = cells
        self.roi_rect = roi_rect
        self.window_width = window_width
        self.window_height = window_height

    @classmethod
    def detect(
        cls,
        inv_bgr: np.ndarray,
        roi_rect: Tuple[int, int, int, int],
        window_width: int,
        window_height: int,
    ) -> "Grid":
        """
        Build a grid by detecting cell contours inside the provided ROI image.
        inv_bgr: BGR image cropped to the inventory ROI (window-relative).
        roi_rect: (x, y, w, h) of the ROI in window-relative pixels.
        """
        expected_size = _scaled_cell_size(window_width, window_height)
        detections = _detect_cells_by_contours(inv_bgr, expected_size)

        cells: List[Cell] = []
        roi_x, roi_y, _, _ = roi_rect

        if not detections:
            return cls([], roi_rect, window_width, window_height)

        # A clipped slot or its contents can yield several contours. Assign each
        # contour to a physical row and column before choosing its best outline.
        pitch = expected_size * 104 / REF_CELL_SIZE
        centers = np.array([d["y"] + d["h"] / 2 for d in detections])
        offsets = (centers[:, None] - centers + pitch / 2) % pitch - pitch / 2
        anchor = int(np.argmax((np.abs(offsets) < pitch * 0.12).sum(axis=0)))
        inliers = np.abs(offsets[:, anchor]) < pitch * 0.12
        phase = (centers[anchor] + np.median(offsets[inliers, anchor])) % pitch
        lattice = {}
        for det, center in zip(detections, centers):
            row = round((center - phase) / pitch)
            col = int((det["x"] + det["w"] / 2) * cls.COLS / roi_rect[2])
            if (
                not 0 <= col < cls.COLS
                or abs(center - phase - row * pitch) > pitch * 0.24
            ):
                continue
            score = abs(det["h"] - expected_size) + abs(det["w"] - expected_size)
            key = (row, col)
            if key not in lattice or score < lattice[key][0]:
                lattice[key] = score, det
        if not lattice:
            return cls([], roi_rect, window_width, window_height)
        # Recover a broken outline only when the other three cells establish
        # its row and at least two other rows establish its column.
        for row in sorted({r for r, _ in lattice}):
            neighbors = [det for (r, _), (_, det) in lattice.items() if r == row]
            if len(neighbors) != cls.COLS - 1:
                continue
            missing = next(c for c in range(cls.COLS) if (row, c) not in lattice)
            column = [det for (_, c), (_, det) in lattice.items() if c == missing]
            if len(column) < 2:
                continue
            across = sorted(column, key=lambda det: det["x"])[len(column) // 2]
            along = sorted(neighbors, key=lambda det: det["y"])[len(neighbors) // 2]
            lattice[row, missing] = (
                0,
                {
                    "x": across["x"],
                    "y": along["y"],
                    "w": across["w"],
                    "h": along["h"],
                    "safe_bounds": (
                        across["safe_bounds"][0],
                        along["safe_bounds"][1],
                        across["safe_bounds"][2],
                        along["safe_bounds"][3],
                    ),
                },
            )
        first_row = min(row for row, _ in lattice)
        for (row, col), (_, det) in sorted(lattice.items()):
            row -= first_row
            idx = row * cls.COLS + col
            dx, dy, dw, dh = det["x"], det["y"], det["w"], det["h"]
            sx1, sy1, sx2, sy2 = det["safe_bounds"]
            abs_safe = (roi_x + sx1, roi_y + sy1, roi_x + sx2, roi_y + sy2)
            cells.append(
                Cell(
                    index=idx,
                    row=row,
                    col=col,
                    x=roi_x + dx,
                    y=roi_y + dy,
                    width=dw,
                    height=dh,
                    safe_bounds=abs_safe,
                )
            )

        return cls(cells, roi_rect, window_width, window_height)

    # ---- Accessors --------------------------------------------------------

    def __len__(self) -> int:
        """Total number of cells."""
        return len(self._cells)

    def __iter__(self) -> Iterator[Cell]:
        """Iterate cells row-by-row, left-to-right, top-to-bottom."""
        return iter(self._cells)

    def cell_by_index(self, index: int) -> Cell:
        """
        Get cell by linear index (row-major).
        index: 0..len(grid)-1
        """
        for cell in self._cells:
            if cell.index == index:
                return cell
        raise IndexError(index)

    def cell(self, row: int, col: int) -> Cell:
        """
        Get cell by (row, col).
        row: 0..ROWS-1
        col: 0..COLS-1
        """
        idx = row * self.COLS + col
        return self.cell_by_index(idx)

    def center_by_index(self, index: int) -> Tuple[float, float]:
        """Center (cx, cy) of cell with given row-major index."""
        return self.cell_by_index(index).center

    def center(self, row: int, col: int) -> Tuple[float, float]:
        """Center (cx, cy) of cell at (row, col)."""
        return self.cell(row, col).center


def scroll_displacement(before: np.ndarray, after: np.ndarray) -> int | None:
    """Find the vertical movement agreed on by distinct columns of item artwork."""
    old = cv2.cvtColor(before, cv2.COLOR_BGR2GRAY)
    new = cv2.cvtColor(after, cv2.COLOR_BGR2GRAY)
    if old.shape != new.shape:
        return None
    height, width = old.shape
    pitch = width // GRID_COLS
    votes = []
    for col in range(GRID_COLS):
        x = round((col + 0.14) * pitch)
        strip = old[:, x : x + round(0.68 * pitch)]
        for offset in (0.18, 0.52, 0.87):
            y = round(offset * pitch)
            tile = new[y : y + max(4, round(0.29 * pitch)), x : x + strip.shape[1]]
            if tile.size == 0 or tile.std() < 10:
                continue
            scores = cv2.matchTemplate(strip[y:], tile, cv2.TM_CCOEFF_NORMED).ravel()
            shift = int(scores.argmax())
            # Repeated stacks can make the same patch match several rows.
            peak = scores[shift]
            scores[max(0, shift - 3) : shift + 4] = -1
            if peak >= 0.84 and peak - scores.max() > 0.04:
                votes.append((shift, col))
    if not votes:
        return None
    groups = [
        [(dy, c) for dy, c in votes if abs(dy - center) <= 2] for center, _ in votes
    ]
    best = max(groups, key=len)
    if len(best) <= len(votes) // 2 or len({c for _, c in best}) < 2:
        return None
    return int(np.median([dy for dy, _ in best]))


def _scaled_cell_size(window_width: int, window_height: int) -> int:
    """
    Scale the reference cell size to the current window.
    """
    scale = stash_ui_scale(window_width, window_height)
    return max(1, int(round(REF_CELL_SIZE * scale)))


def _detect_cells_by_contours(inv_bgr: np.ndarray, cell_size: int) -> List[dict]:
    """
    Detect cell bounding boxes within the inventory ROI using contours.
    Returns a list of dictionaries:
      {
        "x": x,
        "y": y,
        "w": w,
        "h": h,
        "safe_bounds": (ix1, iy1, ix2, iy2),
      }
    """
    if inv_bgr.size == 0:
        return []

    h, w = inv_bgr.shape[:2]

    gray = cv2.cvtColor(inv_bgr, cv2.COLOR_BGR2GRAY)
    gray = cv2.GaussianBlur(gray, (3, 3), 0)

    edges = cv2.Canny(gray, 50, 150)

    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    cells: List[dict] = []
    min_w = cell_size * (1.0 - CELL_SIZE_TOLERANCE)
    max_w = cell_size * (1.0 + CELL_SIZE_TOLERANCE)
    min_h = cell_size * MIN_VISIBLE_RATIO
    max_h = cell_size * (1.0 + CELL_SIZE_TOLERANCE)

    for cnt in contours:
        x, y, bw, bh = cv2.boundingRect(cnt)

        if bw < min_w or bw > max_w:
            continue
        if bh < min_h or bh > max_h:
            continue

        x1 = max(0, x)
        y1 = max(0, y)
        x2 = min(w, x + bw)
        y2 = min(h, y + bh)

        vis_w = x2 - x1
        vis_h = y2 - y1
        if vis_w <= 0 or vis_h <= 0:
            continue

        pad_x = int(vis_w * SHRINK_RATIO_X)
        pad_y = int(vis_h * SHRINK_RATIO_Y)

        ix1 = x1 + pad_x
        iy1 = y1 + pad_y
        ix2 = x2 - pad_x
        iy2 = y2 - pad_y

        if ix2 <= ix1 or iy2 <= iy1:
            continue

        cells.append(
            {
                "x": x1,
                "y": y1,
                "w": vis_w,
                "h": vis_h,
                "safe_bounds": (ix1, iy1, ix2, iy2),
            }
        )

    cells.sort(key=lambda c: (c["y"], c["x"]))
    return cells


def is_empty_cell(
    bright_fraction: float, gray_var: float, edge_fraction: float
) -> bool:
    """
    Decide if a slot is empty based on precomputed metrics.

    Empirically tuned heuristic: mostly dark with low texture and few edges.
    """
    # Primary test: looks dark with few bright pixels
    if bright_fraction >= 0.03:
        return False

    # Fallback
    if gray_var > 700:
        return False
    if edge_fraction > 0.09:
        return False

    return True


def slot_metrics(
    slot_bgr: np.ndarray,
    v_thresh: int = 120,
    canny1: int = 50,
    canny2: int = 150,
) -> Tuple[float, float, float]:
    """
    Compute simple statistics for an inventory slot.

    Returns:
        (bright_fraction, gray_var, edge_fraction)
    """
    if slot_bgr.size == 0:
        raise ValueError("slot_bgr is empty (ROI outside image bounds?)")

    # Brightness stats from HSV V channel
    hsv = cv2.cvtColor(slot_bgr, cv2.COLOR_BGR2HSV)
    v = hsv[:, :, 2]
    bright_fraction = float(np.mean(v > v_thresh))

    # Grayscale variance = how textured / high-contrast the cell is
    gray = cv2.cvtColor(slot_bgr, cv2.COLOR_BGR2GRAY)
    gray_var = float(gray.var())

    # Edge density via Canny
    edges = cv2.Canny(gray, canny1, canny2)
    edge_fraction = float(np.count_nonzero(edges)) / edges.size

    return bright_fraction, gray_var, edge_fraction


def is_slot_empty(
    slot_bgr: np.ndarray,
    v_thresh: int = 120,
    canny1: int = 50,
    canny2: int = 150,
) -> bool:
    """
    Decide if an inventory slot is visually empty using slot metrics.
    """
    bright_fraction, gray_var, edge_fraction = slot_metrics(
        slot_bgr, v_thresh, canny1, canny2
    )
    return is_empty_cell(bright_fraction, gray_var, edge_fraction)
