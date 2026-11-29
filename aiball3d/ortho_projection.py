# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure orthographic calibration; no Blender access, rendering or visibility test.

Coordinates use the image's top-left *edge* as (0, 0), with pixel centres at
(i + .5, j + .5). The inverse needs a signed depth: a pixel alone identifies a
line, not a unique world point. Spans must come from the actual camera frame;
this helper does not infer Blender sensor fit, shift, aspect, crop or framing.
"""
from dataclasses import dataclass
import math


def _number(value):
    if type(value) not in (int, float):
        raise ValueError('finite number required')
    try:
        value = float(value)
    except OverflowError:
        raise ValueError('finite number required') from None
    if not math.isfinite(value):
        raise ValueError('finite number required')
    return value


def _vector(value):
    if type(value) not in (tuple, list) or len(value) != 3:
        raise ValueError('three coordinates required')
    return tuple(_number(x) for x in value)


def _fsum(values):
    try:
        return math.fsum(values)
    except OverflowError:
        raise ValueError('finite number required') from None


def _dot(a, b):
    return _fsum(x*y for x, y in zip(a, b))


@dataclass(frozen=True)
class OrthoProjection:
    """Explicit orthonormal image plane, spans in Blender/world units.

    right/up are world-space unit vectors; normal = right cross up points
    toward the camera. centre is the frame centre on the chosen depth-zero
    plane. Output may lie outside the image; clipping/occlusion are not tested.
    Dimensions are actual output pixels, after any resolution percentage.
    """
    centre: tuple
    right: tuple
    up: tuple
    span_x: float
    span_y: float
    width: int
    height: int

    def __post_init__(self):
        for name in ('centre', 'right', 'up'):
            object.__setattr__(self, name, _vector(getattr(self, name)))
        for name in ('span_x', 'span_y'):
            value = _number(getattr(self, name))
            if value <= 0:
                raise ValueError('positive spans required')
            object.__setattr__(self, name, value)
        for name in ('width', 'height'):
            value = getattr(self, name)
            if type(value) is not int or not 1 <= value <= 16384:
                raise ValueError('pixel dimensions must be integers in 1..16384')
        if (abs(_dot(self.right, self.right)-1) > 1e-10
                or abs(_dot(self.up, self.up)-1) > 1e-10
                or abs(_dot(self.right, self.up)) > 1e-10):
            raise ValueError('orthonormal right/up required')

    @property
    def normal(self):
        r, u = self.right, self.up
        return (r[1]*u[2]-r[2]*u[1], r[2]*u[0]-r[0]*u[2], r[0]*u[1]-r[1]*u[0])

    def world_to_pixel(self, point):
        """Continuous pixel-edge coordinates, not rounded pixel indices."""
        delta = tuple(p-c for p, c in zip(_vector(point), self.centre))
        x = self.width * (.5 + _dot(delta, self.right)/self.span_x)
        y = self.height * (.5 - _dot(delta, self.up)/self.span_y)
        return (_number(x), _number(y))

    def pixel_to_world(self, x, y, *, depth=0.0):
        """Intersect the pixel line with the plane at explicit signed depth."""
        u = (_number(x)/self.width-.5)*self.span_x
        v = (.5-_number(y)/self.height)*self.span_y
        d = _number(depth)
        return tuple(_number(_fsum((c, u*r, v*t, d*n)))
                     for c, r, t, n in zip(self.centre, self.right, self.up, self.normal))
