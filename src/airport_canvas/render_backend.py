"""Platform-agnostic rendering contract.

The geometry layer (``scene_render.display_list``) produces plain dicts such as
``{"type": "line"|"polygon"|"text", "oid": ..., "points": [...], "stroke": ...,
"fill": ..., "width": ...}``. That layer has **no Qt / shapely dependency in its
contract** (see ``audit_platform``), so any UI platform can consume it.

This module defines the small interface a rendering backend must implement:

* desktop today : ``qt_renderer21.CanvasRenderer`` (QGraphicsPathItem)
* future        : Flutter CustomPainter / Skia / Compose Canvas / WebGL

Keep this file free of Qt/shapely imports: it doubles as the porting spec.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Mapping, Optional, Sequence


@dataclass(frozen=True)
class Camera:
    """View transform in world units. `origin` is the world point at the
    viewport centre; `scale` is pixels-per-world-unit."""
    origin_x: float
    origin_y: float
    scale: float
    rotation: float = 0.0


@dataclass(frozen=True)
class RenderStats:
    primitives: int
    backend_items: int
    last_build_ms: float = 0.0
    last_frame_ms: float = 0.0


class RenderBackend(ABC):
    """Turn platform-agnostic primitives into pixels for a view.

    Invariants the desktop implementation already satisfies and a mobile
    backend MUST also satisfy:

    * ``set_camera`` must NOT re-upload primitives (camera changes are cheap).
    * ``set_primitives`` is the only place geometry is rebuilt; call it after an
      edit, not on every pan.
    * ``hit_test`` must use the primitive data, never the rasterised pixels, so
      that tile/raster caching never affects interaction accuracy.
    """

    @abstractmethod
    def set_primitives(self, primitives: Sequence[Mapping[str, Any]]) -> None:
        """Replace the current display list (output of ``display_list``)."""

    @abstractmethod
    def set_camera(self, camera: Camera) -> None:
        """Pan / zoom. Cheap: should only change a transform."""

    @abstractmethod
    def invalidate(self, world_rect: Optional[Any] = None) -> None:
        """Drop cached raster/tiles for a world region (or all when None).
        Call after an edit; pairs with tile caching."""

    @abstractmethod
    def hit_test(self, world_x: float, world_y: float) -> Optional[str]:
        """Return the oid of the primitive at a world point, or None."""

    def stats(self) -> RenderStats:
        raise NotImplementedError
