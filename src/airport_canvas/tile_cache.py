"""Raster tile cache prototype for the airport canvas.

Tiles are rendered with ``QGraphicsScene.render`` so they share the same paint
engine as the current single-pass vector rendering; that keeps a tiled frame
pixel-comparable with a plain vector frame (differences only at tile seams,
controlled by an overlap margin).

This module is intentionally UI-agnostic: it takes a ``QGraphicsScene`` and a
world-space rectangle. The canvas can cache the returned QImages as QPixmaps and
blit them on pan/zoom instead of re-rasterising every vector item.
"""
import math

import numpy as np
from PySide6 import QtCore as C, QtGui as G

Qt = C.Qt


def render_rect(scene, world_rect, px_w, px_h, background=None):
    """Render one world rectangle into a transparent(或指定背景) ARGB image."""
    img = G.QImage(int(px_w), int(px_h), G.QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(G.QColor(background) if background else Qt.GlobalColor.transparent)
    p = G.QPainter(img)
    p.setRenderHint(G.QPainter.RenderHint.Antialiasing)
    p.setRenderHint(G.QPainter.RenderHint.TextAntialiasing)
    p.setRenderHint(G.QPainter.RenderHint.SmoothPixmapTransform)
    scene.render(p, C.QRectF(0, 0, px_w, px_h), C.QRectF(world_rect), Qt.AspectRatioMode.IgnoreAspectRatio)
    p.end()
    return img


def render_tiled(scene, world_rect, px_w, px_h, tile_px=512, overlap=8, background=None):
    """Render the same rectangle by stitching tiles (overlap hides seams)."""
    px_w = int(px_w)
    px_h = int(px_h)
    out = G.QImage(px_w, px_h, G.QImage.Format.Format_ARGB32_Premultiplied)
    out.fill(G.QColor(background) if background else Qt.GlobalColor.transparent)
    painter = G.QPainter(out)
    painter.setRenderHint(G.QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(G.QPainter.RenderHint.SmoothPixmapTransform)
    world_rect = C.QRectF(world_rect)
    sx = world_rect.width() / px_w
    sy = world_rect.height() / px_h
    cols = max(1, math.ceil(px_w / tile_px))
    rows = max(1, math.ceil(px_h / tile_px))
    for cy in range(rows):
        for cx in range(cols):
            x0 = cx * tile_px
            y0 = cy * tile_px
            x1 = min(px_w, x0 + tile_px)
            y1 = min(px_h, y0 + tile_px)
            sub_w = (x1 - x0) + 2 * overlap
            sub_h = (y1 - y0) + 2 * overlap
            sub_world = C.QRectF(
                world_rect.left() + x0 * sx - overlap * sx,
                world_rect.top() + y0 * sy - overlap * sy,
                sub_w * sx,
                sub_h * sy,
            )
            tile = render_rect(scene, sub_world, sub_w, sub_h, background)
            painter.drawImage(C.QPointF(x0 - overlap, y0 - overlap), tile)
    painter.end()
    return out


def _pixels(img):
    w, h = img.width(), img.height()
    bpl = img.bytesPerLine()
    buf = np.frombuffer(img.constBits(), dtype=np.uint8, count=bpl * h).reshape(h, bpl)
    return buf[:, : w * 4].reshape(h, w, 4)


def pixel_diff_ratio(a, b, tolerance=8):
    """Fraction of pixels whose max channel difference exceeds ``tolerance``."""
    pa = _pixels(a).astype(np.int16)
    pb = _pixels(b).astype(np.int16)
    if pa.shape != pb.shape:
        return 1.0
    diff = np.abs(pa - pb).max(axis=2)
    return float((diff > tolerance).mean())
