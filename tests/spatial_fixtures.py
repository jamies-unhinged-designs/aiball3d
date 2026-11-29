# SPDX-License-Identifier: GPL-3.0-or-later
"""Small analytic world-space meshes and a deliberately brute-force oracle."""

from aiball3d.spatial import WorldMesh


CONTEXT = {"scene_uid": "1", "view_layer": "ViewLayer", "frame": 1, "subframe": 0.0}
SUBJECT = {"name": "Cabin", "uid": "2"}
SUPPORT = {"name": "Deck", "uid": "3"}


def patch(identity=SUBJECT, z=0.0, extent=0.5):
    return WorldMesh(dict(identity), [(-extent, -extent, z), (extent, -extent, z),
                                     (extent, extent, z), (-extent, extent, z)],
                     [(0, 1, 2), (0, 2, 3)])


def box(identity=SUBJECT, bottom=0.0, top=1.0, extent=0.5):
    base = patch(identity, bottom, extent)
    vertices = base.vertices + [(x, y, top) for x, y, _ in base.vertices]
    triangles = base.triangles + [(4, 6, 5), (4, 7, 6)]
    for a, b in ((0, 1), (1, 2), (2, 3), (3, 0)):
        triangles.extend([(a, b, b + 4), (a, b + 4, a + 4)])
    return WorldMesh(dict(identity), vertices, triangles)


def combine(identity, *meshes):
    vertices, triangles = [], []
    for mesh in meshes:
        offset = len(vertices)
        vertices.extend(mesh.vertices)
        triangles.extend(tuple(i + offset for i in t) for t in mesh.triangles)
    return WorldMesh(dict(identity), vertices, triangles)


def translate(mesh, x=0.0, y=0.0, z=0.0):
    return WorldMesh(dict(mesh.identity), [(a + x, b + y, c + z)
                                          for a, b, c in mesh.vertices], mesh.triangles[:])


class ReferenceCaster:
    """Highest triangle Z at XY inside the inclusive downward interval.

    Brute-force XY barycentric intersection; vertical/degenerate triangles
    have no projected area and are skipped. This oracle is for small analytic
    fixtures, not a claim about Blender's edge-aligned BVH behavior.
    """

    def __init__(self, mesh):
        self.mesh = mesh
        self.calls = []

    def __call__(self, x, y, z_top, z_bottom):
        self.calls.append((x, y, z_top, z_bottom))
        highest = None
        for triangle in self.mesh.triangles:
            a, b, c = (self.mesh.vertices[i] for i in triangle)
            ux, uy = b[0] - a[0], b[1] - a[1]
            vx, vy = c[0] - a[0], c[1] - a[1]
            determinant = ux * vy - uy * vx
            if determinant == 0:
                continue
            dx, dy = x - a[0], y - a[1]
            u = (dx * vy - dy * vx) / determinant
            v = (ux * dy - uy * dx) / determinant
            if u >= 0 and v >= 0 and u + v <= 1:
                z = a[2] + u * (b[2] - a[2]) + v * (c[2] - a[2])
                if z_bottom <= z <= z_top:
                    highest = z if highest is None else max(highest, z)
        return highest


class FakeClock:
    def __init__(self, value=0.0):
        self.value = value

    def __call__(self):
        return self.value
