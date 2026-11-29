# SPDX-License-Identifier: GPL-3.0-or-later
"""Disposable add-on used only by the live integration test."""
import bpy

bl_info = {"name": "Astra Test Fixture", "version": (1, 0, 0), "blender": (5, 2, 0), "category": "Development"}


class ASTRAFIXTURE_OT_check(bpy.types.Operator):
    bl_idname = "astra_fixture.check"
    bl_label = "Astra Fixture Check"

    def execute(self, context):
        print("Astra fixture operator executed")
        return {'FINISHED'}


def register():
    if bpy.app.driver_namespace.get("astra_fixture_fail_registration"):
        raise RuntimeError("Intentional Astra fixture registration failure")
    bpy.utils.register_class(ASTRAFIXTURE_OT_check)


def unregister():
    if hasattr(bpy.types, "ASTRAFIXTURE_OT_check"):
        bpy.utils.unregister_class(ASTRAFIXTURE_OT_check)
