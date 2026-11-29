# SPDX-License-Identifier: GPL-3.0-or-later
"""Pinhole projection in top-left pixel-edge coordinates; no visibility test."""
from dataclasses import dataclass
import math
try:
    from .ortho_projection import _vector, _number, _dot
except ImportError:  # isolated worker's copied modules
    from ortho_projection import _vector, _number, _dot


@dataclass(frozen=True)
class PerspectiveProjection:
    position: tuple
    right: tuple
    up: tuple
    forward: tuple
    tan_half_x: float
    width: int
    height: int

    def __post_init__(self):
        for name in ('position', 'right', 'up', 'forward'):
            object.__setattr__(self, name, _vector(getattr(self, name)))
        t = _number(self.tan_half_x)
        if not 0 < t <= 10:
            raise ValueError('invalid field of view')
        object.__setattr__(self, 'tan_half_x', t)
        if any(type(n) is not int or not 1 <= n <= 16384 for n in (self.width, self.height)):
            raise ValueError('invalid dimensions')
        r, u, f = self.right, self.up, self.forward
        if any(abs(_dot(v, v)-1) > 1e-6 for v in (r, u, f)) or any(abs(_dot(a, b)) > 1e-6 for a, b in ((r,u), (r,f), (u,f))):
            raise ValueError('orthonormal axes required')
        cross = (r[1]*u[2]-r[2]*u[1], r[2]*u[0]-r[0]*u[2], r[0]*u[1]-r[1]*u[0])
        if any(abs(a+b) > 1e-6 for a,b in zip(cross, f)):
            raise ValueError('invalid handedness')

    def world_to_pixel(self, point):
        """Project a point in front of the camera; does not check clipping or occlusion."""
        delta = tuple(p-c for p,c in zip(_vector(point), self.position))
        depth = _dot(delta, self.forward)
        if depth <= 0:
            raise ValueError('point must be in front of camera')
        denominator = 2 * self.tan_half_x * depth
        if not math.isfinite(denominator) or denominator <= 0:
            raise ValueError('projection denominator must be positive and finite')
        scale = _number(self.width / denominator)
        return (_number(self.width/2 + scale*_dot(delta, self.right)),
                _number(self.height/2 - scale*_dot(delta, self.up)))
