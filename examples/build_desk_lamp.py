# SPDX-License-Identifier: GPL-3.0-or-later
"""Small deterministic desk lamp. Run build() on Blender's main thread.

Dimensions are Blender units. Adjust the constants and rerun; only the owned
collection is replaced. No assets, packages or network access are needed.
"""
import sys

import bpy

COLLECTION = "AIBall3D_DeskLamp"
OWNER_KEY = "aiball3d_example_owner"
OWNER = "desk_lamp_v1"
SOURCE = "examples/build_desk_lamp.py"
BASE_WIDTH = 0.4
BASE_DEPTH = 0.3
BASE_HEIGHT = 0.06
SUPPORT_HEIGHT = 0.55
ARM_LENGTH = 0.45
HEAD_LENGTH = 0.22


def tag(obj):
    """Tag the actual calling line; wrap each factory call at its build site."""
    caller = sys._getframe(1)
    try:
        obj["aiball3d_source_script"] = SOURCE
        obj["aiball3d_source_function"] = caller.f_code.co_qualname
        obj["aiball3d_source_line"] = caller.f_lineno
    finally:
        del caller  # Do not retain build frames or their Blender objects.
    return obj


def make_box(collection, name, dimensions, location):
    """Create a box with applied dimensions and a small evaluated bevel."""
    x, y, z = (v / 2 for v in dimensions)
    vertices = [(-x, -y, -z), (-x, -y, z), (-x, y, -z), (-x, y, z),
                (x, -y, -z), (x, -y, z), (x, y, -z), (x, y, z)]
    faces = [(0, 2, 6, 4), (1, 5, 7, 3), (0, 4, 5, 1),
                 (2, 3, 7, 6), (0, 1, 3, 2), (4, 6, 7, 5)]
    mesh = bpy.data.meshes.new(name + "Mesh")
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    obj.location = location
    obj[OWNER_KEY] = OWNER
    bevel = obj.modifiers.new("Soft edges", "BEVEL")
    bevel.width = 0.01
    bevel.segments = 2
    return obj


def build():
    """Replace only an intact, exclusively owned example collection."""
    dimensions = (BASE_WIDTH, BASE_DEPTH, BASE_HEIGHT, SUPPORT_HEIGHT, ARM_LENGTH, HEAD_LENGTH)
    if any(not isinstance(v, (int, float)) or not 0 < v < 10 for v in dimensions):
        raise ValueError("lamp dimensions must be positive and below 10")
    old = bpy.data.collections.get(COLLECTION)
    names = ("Lamp_Base", "Lamp_Support", "Lamp_Arm", "Lamp_Head")
    if any((obj := bpy.data.objects.get(name)) is not None and
           (old is None or obj.name not in old.objects) for name in names):
        raise RuntimeError("desk lamp object name is already in use")
    if old is not None:
        if (old.get(OWNER_KEY) != OWNER or old.children or old.users != 1 or
                old.name not in bpy.context.scene.collection.children or
                any(obj.get(OWNER_KEY) != OWNER or len(obj.users_collection) != 1
                    for obj in old.objects)):
            raise RuntimeError("desk lamp collection is not exclusively owned")
        for obj in list(old.objects):
            mesh = obj.data if obj.type == 'MESH' else None
            bpy.data.objects.remove(obj, do_unlink=True)
            if mesh is not None and mesh.users == 0:
                bpy.data.meshes.remove(mesh)
        bpy.data.collections.remove(old)
    collection = bpy.data.collections.new(COLLECTION)
    collection[OWNER_KEY] = OWNER
    bpy.context.scene.collection.children.link(collection)
    tag(make_box(collection, "Lamp_Base", (BASE_WIDTH, BASE_DEPTH, BASE_HEIGHT),
                 (0, 0, BASE_HEIGHT / 2)))
    tag(make_box(collection, "Lamp_Support", (0.06, 0.06, SUPPORT_HEIGHT),
                 (-0.14, 0, BASE_HEIGHT + SUPPORT_HEIGHT / 2)))
    tag(make_box(collection, "Lamp_Arm", (ARM_LENGTH, 0.06, 0.06),
                 (-0.14 + ARM_LENGTH / 2, 0, BASE_HEIGHT + SUPPORT_HEIGHT)))
    tag(make_box(collection, "Lamp_Head", (HEAD_LENGTH, 0.16, 0.10),
                 (-0.14 + ARM_LENGTH, 0, BASE_HEIGHT + SUPPORT_HEIGHT - 0.05)))
    return collection


if __name__ == "__main__":
    build()
