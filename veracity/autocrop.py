"""Find the picture inside a screenshot or a captioned image.

Two detectors work together:

* A picture on a flat page: the page color is read from the image border.
  Whatever is left after removing the page and thin things such as text must be
  one large rectangle with sharp, straight sides.
* A caption bar at the top or bottom: a row whose brightness changes sharply
  across at least 80% of the width marks its edge. The bar itself must be flat,
  apart from its text, or ordinary horizons and tabletops would qualify.
"""
from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO

import cv2
import numpy as np
from PIL import Image, ImageOps


# Minimum fraction of width that a qualifying row must cover.
_MIN_WIDTH_COVERAGE = 0.80
# Maximum fraction of image height that a detected banner may occupy.
_MAX_BANNER_HEIGHT_FRAC = 0.30
# Minimum banner height in rows (avoids single-pixel edge artifacts).
_MIN_BANNER_ROWS = 8
# Multiplier over baseline std used to set the spike threshold.
_THRESHOLD_STD_FACTOR = 2.5
# Absolute floor for the spike threshold (gradient units).
_THRESHOLD_FLOOR = 5.0
# A caption bar is a flat color plus text, so two tones cover most of it.
_FLAT_TONE_RANGE = 6
_MIN_FLAT_COVERAGE = 0.72
# Longest side used when looking for a picture on a page.
_PAGE_SIZE = 720
# How far a pixel must be from the page color to belong to something else.
_PAGE_TOLERANCE = 14
# Minimum confidence value required to expose the button to the user.
CONFIDENCE_THRESHOLD = 0.50


SCREENSHOT_REASON = "This looks like a screenshot with a picture in it."
CAPTION_REASON = "This may have text added above or below it."


@dataclass
class OverlayCropResult:
    has_overlay: bool
    confidence: float           # 0-1; how strongly the banner signal stands out
    crop_box: tuple[float, float, float, float] | None  # (left, top, w, h) normalized
    method: str                 # human-readable description of what was found
    reason: str = ""            # one sentence for people deciding whether to use it


def detect_overlay_crop(image_bytes: bytes) -> OverlayCropResult:
    """Detect social-media text banners and return a suggested crop.

    Runs Sobel Y-gradient row scanning in both the top and bottom edge zones.
    Returns an :class:`OverlayCropResult` describing whether a croppable
    overlay was found and, if so, the normalized crop box that removes it.
    """
    try:
        with Image.open(BytesIO(image_bytes)) as img:
            rgb = np.array(ImageOps.exif_transpose(img).convert("RGB"))
    except Exception:
        return OverlayCropResult(has_overlay=False, confidence=0.0, crop_box=None, method="")

    H, W = rgb.shape[:2]
    if H < 40 or W < 40:
        return OverlayCropResult(has_overlay=False, confidence=0.0, crop_box=None, method="")

    if picture := _find_picture_on_page(rgb):
        return OverlayCropResult(True, 1.0, picture, "Detected: picture on a flat background", SCREENSHOT_REASON)

    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    abs_sobel = _abs_sobel_y(gray)
    row_means = abs_sobel.mean(axis=1)  # shape: (H,)

    # Characterise interior gradient to build a relative threshold.
    center_lo = int(H * 0.20)
    center_hi = int(H * 0.80)
    interior = row_means[center_lo:center_hi]
    if interior.size == 0:
        return OverlayCropResult(has_overlay=False, confidence=0.0, crop_box=None, method="")

    baseline = float(np.median(interior))
    std = float(interior.std())
    threshold = max(_THRESHOLD_FLOOR, baseline + _THRESHOLD_STD_FACTOR * std)

    # A caption bar, but not a horizon, a tabletop or an empty border.
    def bar(found, from_bottom):
        if found is None:
            return None
        row = round(found[0] * H)
        region = gray[row:] if from_bottom else gray[:row]
        return found if _is_flat(region) and _has_text(region) else None

    bottom = _scan_banner(row_means, abs_sobel, H, W, threshold, from_bottom=True)
    top = _scan_banner(row_means, abs_sobel, H, W, threshold, from_bottom=False)

    bottom, top = bar(bottom, True), bar(top, False)

    if bottom is None and top is None:
        return OverlayCropResult(has_overlay=False, confidence=0.0, crop_box=None, method="")

    top_frac = top[0] if top is not None else 0.0
    top_conf = top[1] if top is not None else 0.0
    bottom_frac = bottom[0] if bottom is not None else 1.0
    bottom_conf = bottom[1] if bottom is not None else 0.0

    h = bottom_frac - top_frac
    if h <= 0.10:
        return OverlayCropResult(has_overlay=False, confidence=0.0, crop_box=None, method="")

    confidence = max(top_conf, bottom_conf)
    if confidence < CONFIDENCE_THRESHOLD:
        return OverlayCropResult(has_overlay=False, confidence=confidence, crop_box=None, method="")

    parts = []
    if top is not None:
        parts.append("top text banner")
    if bottom is not None:
        parts.append("bottom text banner")
    method = "Detected: " + " and ".join(parts)

    # Cutting a bar off a page that is mostly empty still leaves the page.
    if _is_page(rgb[round(top_frac * H):round(bottom_frac * H)]):
        return OverlayCropResult(has_overlay=False, confidence=0.0, crop_box=None, method="")

    left, width = _trim_sides(rgb[round(top_frac * H):round(bottom_frac * H)])
    return OverlayCropResult(
        has_overlay=True,
        confidence=confidence,
        crop_box=(left, top_frac, width, h),
        method=method,
        reason=CAPTION_REASON,
    )


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _is_flat(region: np.ndarray) -> bool:
    """Whether a background tone and a text tone cover most of a region."""
    counts = np.bincount(region.ravel(), minlength=256).astype(np.float64)
    covered = 0.0
    for _ in range(2):
        tone = int(counts.argmax())
        near = slice(max(0, tone - _FLAT_TONE_RANGE), tone + _FLAT_TONE_RANGE + 1)
        covered += counts[near].sum()
        counts[near] = 0
    return covered / region.size >= _MIN_FLAT_COVERAGE


def _has_text(region: np.ndarray) -> bool:
    """Whether sharp marks are spread along a bar, as letters are."""
    marks = np.abs(np.diff(region.astype(np.int16), axis=1)) > 45
    return sum(part.any() for part in np.array_split(marks, 24, axis=1)) >= 5


def _trim_sides(rgb: np.ndarray) -> tuple[float, float]:
    """Drop empty columns beside a picture. Returns its left edge and width."""
    page = np.median(np.concatenate([rgb[:, :3].reshape(-1, 3), rgb[:, -3:].reshape(-1, 3)]), axis=0)
    used = np.flatnonzero((np.abs(rgb.astype(np.int16) - page).max(axis=2) > _PAGE_TOLERANCE).mean(axis=0) > 0.02)
    # Wide gaps are more likely part of the picture.
    if not used.size or max(used[0], rgb.shape[1] - 1 - used[-1]) > rgb.shape[1] * 0.12:
        return 0.0, 1.0
    return float(used[0] / rgb.shape[1]), float((used[-1] + 1 - used[0]) / rgb.shape[1])


def _is_page(rgb: np.ndarray) -> bool:
    """Whether what remains is an empty page with something small on it."""
    edge = np.concatenate([rgb[-3:].reshape(-1, 3), rgb[:, -3:].reshape(-1, 3)])
    page = np.median(edge, axis=0)
    step = max(1, max(rgb.shape[:2]) // 500)
    pixels = rgb[::step, ::step].astype(np.int16)
    empty = np.abs(pixels - page).max(axis=2) <= _PAGE_TOLERANCE
    return bool(0.75 <= empty.mean() < 0.995)


def _dense_span(density: np.ndarray) -> tuple[int, int]:
    """Trim sparse ends, by at most an eighth of the length at each end."""
    reach = len(density) // 8 + 1
    start = next((i for i in range(reach) if density[i] >= 0.7), 0)
    end = next((i for i in range(reach) if density[-1 - i] >= 0.7), 0)
    return start, len(density) - end


def _find_picture_on_page(rgb: np.ndarray) -> tuple[float, float, float, float] | None:
    """Find one large, sharp-edged picture on a flat page. Returns its box."""
    scale = min(1.0, _PAGE_SIZE / max(rgb.shape[:2]))
    small = cv2.resize(rgb, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA).astype(np.int16)
    height, width = small.shape[:2]

    # The page reaches the edges of a screenshot.
    border = np.concatenate([part.reshape(-1, 3) for part in (small[:4], small[-4:], small[:, :4], small[:, -4:])])
    tones = border // 8
    colors, counts = np.unique(tones, axis=0, return_counts=True)
    page = np.median(border[(tones == colors[counts.argmax()]).all(axis=1)], axis=0)
    away = np.abs(small - page).max(axis=2)
    mask = (away > _PAGE_TOLERANCE).astype(np.uint8)

    # Closing fills small page-colored spots in the picture. Opening then drops
    # text, icons and rules, which are thin.
    close = max(3, round(min(height, width) * 0.012)) | 1
    thick = max(9, round(min(height, width) * 0.09)) | 1
    solid = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((close, close), np.uint8))
    solid = cv2.morphologyEx(solid, cv2.MORPH_OPEN, np.ones((thick, thick), np.uint8))
    count, _, stats, _ = cv2.connectedComponentsWithStats(solid, connectivity=4)
    # A status bar or a button can be a large block too, so try a few.
    largest = 1 + np.argsort(-stats[1:count, cv2.CC_STAT_AREA])[:3]
    boxes = (_picture_box(small, mask, solid, away, stats[index]) for index in largest)
    return next((box for box in boxes if box), None)


def _picture_box(small, mask, solid, away, stat) -> tuple[float, float, float, float] | None:
    """The normalized box of one block, if it is a picture."""
    height, width = mask.shape
    left, top, w, h, _ = stat
    # Text close to the picture can stretch the box. Move each side in to the
    # first row or column that is mostly picture.
    filled = mask[top:top + h, left:left + w]
    rows = _dense_span(filled.mean(axis=1))
    columns = _dense_span(filled[rows[0]:rows[1]].mean(axis=0))
    top, h = top + rows[0], rows[1] - rows[0]
    left, w = left + columns[0], columns[1] - columns[0]
    area = int(solid[top:top + h, left:left + w].sum())
    share = w * h / (width * height)
    if not 0.05 <= share <= 0.92 or w < width * 0.35 or h < height * 0.1 or area < w * h * 0.75:
        return None

    # Everything around the picture is page, apart from text and icons.
    outside = np.ones((height, width), bool)
    outside[top:top + h, left:left + w] = False
    if (mask[outside] == 0).mean() < 0.7:
        return None
    # A panel or a button is one color. A picture isn't.
    inside = small[top:top + h, left:left + w]
    if _is_flat(inside.mean(axis=2).astype(np.uint8)):
        return None
    # The sides that sit on the page must be sharp and straight.
    right, bottom = left + w, top + h
    sides = []
    if top > 3:
        sides.append((away[top + 2, left:right], away[top - 3, left:right]))
    if height - bottom > 3:
        sides.append((away[bottom - 3, left:right], away[bottom + 2, left:right]))
    if left > 3:
        sides.append((away[top:bottom, left + 2], away[top:bottom, left - 3]))
    if width - right > 3:
        sides.append((away[top:bottom, right - 3], away[top:bottom, right + 2]))
    for near, far in sides:
        if (near > _PAGE_TOLERANCE).mean() < 0.6 or (far <= _PAGE_TOLERANCE).mean() < 0.92:
            return None
    if not sides:
        return None
    return (float(left / width), float(top / height), float(w / width), float(h / height))


def _abs_sobel_y(gray: np.ndarray) -> np.ndarray:
    sobel = cv2.Sobel(gray.astype(np.float32), cv2.CV_32F, 0, 1, ksize=3)
    return np.abs(sobel)


def _scan_banner(
    row_means: np.ndarray,
    abs_sobel: np.ndarray,
    H: int,
    W: int,
    threshold: float,
    *,
    from_bottom: bool,
) -> tuple[float, float] | None:
    """Scan for a text banner at one edge.

    Searches the top or bottom ``_MAX_BANNER_HEIGHT_FRAC`` of the image for
    rows that simultaneously have above-threshold average gradient AND span
    at least ``_MIN_WIDTH_COVERAGE`` of the image width.  The crop line is
    the *topmost* such row for a bottom banner (border with image content)
    or the *bottommost* such row for a top banner.

    Returns ``(normalized_crop_line, confidence)`` or ``None``.

    * ``from_bottom=True``:  banner occupies rows ``[crop_row, H)``;
      crop box keeps ``[0, crop_row)`` → crop_line = ``crop_row / H``.
    * ``from_bottom=False``: banner occupies rows ``[0, crop_row]``;
      crop box keeps ``(crop_row, H)`` → crop_line = ``(crop_row + 1) / H``.
    """
    # Define the edge zone to search.
    if from_bottom:
        zone_lo = int(H * (1.0 - _MAX_BANNER_HEIGHT_FRAC))
        zone_hi = H
    else:
        zone_lo = 0
        zone_hi = int(H * _MAX_BANNER_HEIGHT_FRAC) + 1

    col_threshold = threshold * 0.30

    # Collect all rows in the zone that exceed the gradient threshold AND
    # have sufficient width coverage. We look for the row nearest the image
    # content (topmost for a bottom banner; bottommost for a top banner).
    crop_row: int | None = None

    for r in range(zone_lo, zone_hi):
        if row_means[r] <= threshold:
            continue
        row_grad = abs_sobel[r, :]
        if float((row_grad > col_threshold).mean()) < _MIN_WIDTH_COVERAGE:
            continue
        # This row qualifies. For bottom banners we want the smallest index
        # (topmost); for top banners the largest index (bottommost).
        if from_bottom:
            if crop_row is None or r < crop_row:
                crop_row = r
        else:
            if crop_row is None or r > crop_row:
                crop_row = r

    if crop_row is None:
        return None

    # Validate: the resulting banner region must be tall enough to be real.
    banner_height = (H - crop_row) if from_bottom else (crop_row + 1)
    if banner_height < _MIN_BANNER_ROWS:
        return None

    # Confidence: how strongly the boundary row's gradient exceeds the
    # threshold.  A text banner on a black/solid background produces a very
    # prominent edge at the boundary even though the *average* gradient of
    # the entire banner region may be low (mostly solid background).
    boundary_strength = float(row_means[crop_row])
    raw_ratio = (boundary_strength - threshold) / (threshold + 1e-6)
    confidence = min(1.0, max(0.0, raw_ratio))

    if from_bottom:
        return (crop_row / H, confidence)
    else:
        return ((crop_row + 1) / H, confidence)
