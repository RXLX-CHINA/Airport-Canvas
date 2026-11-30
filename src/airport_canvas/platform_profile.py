"""Platform performance budgets.

Values are derived from measurements on the current desktop build
(ZSQD: 17 374 primitives -> 5 753 Qt items; full re-raster ~47 ms; pan-by-blit
~2.1 ms) and from typical mobile constraints. They are *targets for validation*,
not hard runtime limits: use them to decide LOD, tile size and whether a change
is acceptable.

Nothing here imports a UI toolkit, so it can be copied to any platform port.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class PlatformProfile:
    name: str
    target_fps: int
    frame_budget_ms: float          # 1000 / target_fps, minus input latency headroom
    max_primitives_full: int         # above this, enable LOD / cull before upload
    render_memory_mb: float          # budget for raster tiles / GPU textures
    tile_px: int                     # raster tile edge in device pixels
    tile_texture_format: str         # rgba8888 (desktop) / astc|etc2 (mobile)
    use_gpu: bool
    lod_levels: int


DESKTOP = PlatformProfile(
    name="desktop", target_fps=60, frame_budget_ms=16.7, max_primitives_full=20000,
    render_memory_mb=512.0, tile_px=1024, tile_texture_format="rgba8888", use_gpu=False, lod_levels=1,
)

# 60 Hz, weak Mali/Adreno fill rate, tight memory, thermal throttling.
MOBILE = PlatformProfile(
    name="mobile", target_fps=60, frame_budget_ms=16.7, max_primitives_full=4000,
    render_memory_mb=150.0, tile_px=512, tile_texture_format="astc", use_gpu=True, lod_levels=3,
)

_BY_NAME = {"desktop": DESKTOP, "mobile": MOBILE}


def for_platform(name: str) -> PlatformProfile:
    return _BY_NAME.get(name, DESKTOP)


def exceeds_budget(profile: PlatformProfile, primitive_count: int, memory_mb: float = 0.0) -> bool:
    return primitive_count > profile.max_primitives_full or memory_mb > profile.render_memory_mb
