"""Synthetic RGB-D landmarks. Right-handed, column vectors, millimetres."""
import numpy as np
from PIL import ImageDraw

COLORS = [(255, 0, 0), (0, 255, 0), (0, 0, 255)]
BASE_CAMERA = np.array([[1, 0, 0, 300], [0, -1, 0, 100],
                        [0, 0, -1, 600], [0, 0, 0, 1]], dtype=float)


def observations(image, number, missing=False):
    """Add three labelled fiducials to the simulated camera image."""
    gray = np.asarray(image.convert("L"))
    y, x = np.where(gray > 110)
    if not len(x):
        raise ValueError("目标缺失")
    center = np.array([(x.min()+x.max())/2, (y.min()+y.max())/2])
    theta = np.deg2rad((number*15) % 360)
    dx = np.array([np.cos(theta), np.sin(theta)])*32
    dy = np.array([-dx[1], dx[0]])
    depth = np.zeros(gray.shape, float)
    draw = ImageDraw.Draw(image)
    for i, offset in enumerate(([0, 0], dx, dy)):
        if missing and i == 2:
            continue
        u, v = np.rint(center + offset).astype(int)
        draw.rectangle((u-3, v-3, u+3, v+3), COLORS[i])
        depth[v-3:v+4, u-3:u+4] = 480 + number % 7
    return depth


def locate(image, depth):
    pixels = np.asarray(image)
    h, w = depth.shape
    points = []
    for color in COLORS:
        v, u = np.where(np.all(pixels == color, axis=2) & (depth > 0))
        if len(u) < 9:
            raise ValueError("方向标记或深度缺失")
        z = depth[v, u]
        points.append(np.median(np.column_stack(((u-w/2)*z/800, (v-h/2)*z/800, z)), axis=0))
    origin, px, py = points
    x = px-origin
    z = np.cross(x, py-origin)
    if np.linalg.norm(z) < 1 or not np.isfinite(points).all():
        raise ValueError("方向标记退化")
    x /= np.linalg.norm(x)
    z /= np.linalg.norm(z)
    pose = np.eye(4)
    pose[:3, :3] = np.column_stack((x, np.cross(z, x), z))
    pose[:3, 3] = origin
    return (BASE_CAMERA @ pose).round(8).tolist()
