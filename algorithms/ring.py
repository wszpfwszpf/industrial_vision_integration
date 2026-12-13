"""Adapted from vision_metrology algebraic fit and industrial_defect_inspection A01."""
from dataclasses import dataclass
import numpy as np


@dataclass(frozen=True)
class View:
    camera: str
    part: str
    diameter: float
    dark: int
    ok: bool
    image: object
    metadata: dict | None = None


def inspect(frame, scale, nominal, tolerance, limit, region=(.55, .92)):
    gray = np.asarray(frame.image.convert("L"))
    mask = gray > 110
    rows = np.flatnonzero(mask.any(axis=1))
    if len(rows) < 10:
        raise ValueError("外轮廓缺失")
    # Left and right silhouette points, excluding the inner bore.
    edges = np.r_[mask[rows].argmax(1), mask.shape[1]-1-mask[rows, ::-1].argmax(1)]
    points = np.column_stack((edges, np.tile(rows, 2)))
    origin = points.mean(axis=0)
    span = np.abs(points-origin).max()
    x, y = ((points-origin)/span).T
    (a, b, c), _, rank, _ = np.linalg.lstsq(
        np.column_stack((2*x, 2*y, np.ones_like(x))), x*x+y*y, rcond=None)
    if rank != 3 or a*a+b*b+c <= 0:
        raise ValueError("圆拟合失败")
    radius = span * np.sqrt(a*a+b*b+c)
    cx, cy = origin + span * np.array([a, b])
    yy, xx = np.ogrid[:gray.shape[0], :gray.shape[1]]
    d2 = (xx-cx)**2 + (yy-cy)**2
    roi = (d2 > (region[0]*radius)**2) & (d2 < (region[1]*radius)**2)
    if not roi.any():
        raise ValueError("检测区域为空")
    dark = int(np.count_nonzero((gray < 90) & roi))
    diameter = float(2*radius*scale)
    ok = abs(diameter-nominal) <= tolerance and dark < limit
    return View(frame.camera_id, frame.workpiece_id, diameter, dark, ok, frame.image)
