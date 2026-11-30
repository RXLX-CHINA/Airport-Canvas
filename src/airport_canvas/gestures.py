"""Platform-agnostic interaction intents.

Today the editors receive raw mouse events (``click/motion/release/wheel``) via
the Qt adapter. On touch devices the same user intent arrives differently
(tap / long-press / two-finger pinch / inertia scroll). To keep the business
logic portable, express *intent* as a ``Gesture`` and let each platform supply
its own adapter (mouse->gesture now, touch->gesture later).

This module has no UI imports.
"""
from dataclasses import dataclass
from enum import Enum


class GestureType(Enum):
    TAP = "tap"
    DOUBLE_TAP = "double_tap"
    LONG_PRESS = "long_press"
    DRAG = "drag"
    PAN = "pan"
    PINCH = "pinch"
    WHEEL = "wheel"
    HOVER = "hover"


@dataclass(frozen=True)
class Gesture:
    kind: GestureType
    world_x: float = 0.0
    world_y: float = 0.0
    dx: float = 0.0          # world units since last event (drag/pan)
    dy: float = 0.0
    scale: float = 1.0       # relative zoom for pinch/wheel (>1 zoom in)
    rotation: float = 0.0    # radians, for two-finger rotate
    button: int = 0
    modifiers: int = 0


# Semantic aliases a mobile adapter can emit directly.
TOUCH_TAP = GestureType.TAP
TOUCH_LONG_PRESS = GestureType.LONG_PRESS
TOUCH_PINCH = GestureType.PINCH
TOUCH_PAN = GestureType.PAN
