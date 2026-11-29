# SPDX-License-Identifier: GPL-3.0-or-later
"""Five-minute AIBALL 3D quick-start example.

Builds a small two-part prop (a crate over a support plinth) with a deliberate
80 mm (0.08 BU) vertical placement gap, inspects it with ``scene_digest``,
``mesh_audit``, and ``spatial_map``, reports the detected failure, lowers the
crate onto the plinth, and re-verifies that all checks pass.

Run in Blender 5.2 LTS or 5.3 (or a Python 3.13 environment with ``bpy``):
    python examples/quickstart.py
"""

import json
from pathlib import Path
import sys

try:
    import aiball3d  # noqa: F401
except ModuleNotFoundError:
    _PACKAGE_ROOT = Path(__file__).resolve().parents[1]
    if str(_PACKAGE_ROOT) not in sys.path:
        sys.path.insert(0, str(_PACKAGE_ROOT))

from aiball3d._compat import is_supported_blender
from aiball3d.blender_spatial import spatial_map
from aiball3d.mesh_audit import mesh_audit
from aiball3d.scene_digest import scene_digest

COLLECTION = "AIBALL3D_Quickstart"
OWNER_KEY = "aiball3d_example_owner"
OWNER = "quickstart_v1"
SOURCE = "examples/quickstart.py"
PLINTH_NAME = "Quickstart_Plinth"
CRATE_NAME = "Quickstart_Crate"
SEEDED_GAP_BU = 0.08


def _tag(obj):
    caller = sys._getframe(1)
    try:
        obj[OWNER_KEY] = OWNER
        obj["aiball3d_source_script"] = SOURCE
        obj["aiball3d_source_function"] = caller.f_code.co_qualname
        obj["aiball3d_source_line"] = caller.f_lineno
    finally:
        del caller
    return obj


def _make_box(bpy, collection, name, dimensions, location):
    hx, hy, hz = (d / 2.0 for d in dimensions)
    vertices = [
        (-hx, -hy, -hz), (-hx, -hy, hz), (-hx, hy, -hz), (-hx, hy, hz),
        (hx, -hy, -hz), (hx, -hy, hz), (hx, hy, -hz), (hx, hy, hz),
    ]
    faces = [
        (0, 2, 6, 4), (1, 5, 7, 3), (0, 4, 5, 1),
        (2, 3, 7, 6), (0, 1, 3, 2), (4, 6, 7, 5),
    ]
    mesh = bpy.data.meshes.new(name + "Mesh")
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    obj.location = location
    return obj


def _remove_owned_collection(bpy):
    old = bpy.data.collections.get(COLLECTION)
    if old is None:
        return
    if (old.get(OWNER_KEY) != OWNER or old.children or old.users != 1
            or old.name not in bpy.context.scene.collection.children
            or any(o.get(OWNER_KEY) != OWNER or len(o.users_collection) != 1
                   for o in old.objects)):
        raise RuntimeError(f"Collection {COLLECTION!r} is not exclusively owned by quickstart")
    for obj in list(old.objects):
        mesh = obj.data if obj.type == "MESH" else None
        bpy.data.objects.remove(obj, do_unlink=True)
        if mesh is not None and mesh.users == 0:
            bpy.data.meshes.remove(mesh)
    bpy.data.collections.remove(old)


def _spatial_request(bpy, subject, support):
    scene = bpy.context.scene
    request = {
        "context": {
            "scene_uid": str(scene.session_uid),
            "view_layer": bpy.context.view_layer.name,
            "frame": scene.frame_current,
            "subframe": float(scene.frame_subframe),
        },
        "subject": {"name": subject.name, "uid": str(subject.session_uid)},
        "support": {"name": support.name, "uid": str(support.session_uid)},
    }
    if scene.unit_settings.system == "NONE":
        request["tolerance_bu"] = 0.002
    else:
        request["tolerance_m"] = 0.002
    return request


def _inspect_prop(bpy, plinth, crate):
    digest = json.loads(scene_digest(
        query="Quickstart_",
        fields=("name", "type", "dims", "coll", "verts", "source"),
    ))
    audit = json.loads(mesh_audit(
        [plinth, crate],
        evaluated=False,
        checks=("counts", "components", "topology", "orientation", "degeneracy", "interpenetration"),
        allow_boundary=False,
    ))
    spatial = json.loads(spatial_map(_spatial_request(bpy, crate, plinth)))
    return digest, audit, spatial


def run_quickstart(*, cleanup=False, quiet=False):
    """Build prop with a seeded gap, detect it, correct it, and verify."""
    import bpy

    if not is_supported_blender(bpy.app.version):
        raise RuntimeError("Blender 5.2 LTS or 5.3 is required")
    if bpy.context.mode != "OBJECT":
        raise RuntimeError("Object Mode is required")

    def log(message):
        if not quiet:
            print(message, flush=True)

    _remove_owned_collection(bpy)
    for name in (PLINTH_NAME, CRATE_NAME):
        if bpy.data.objects.get(name) is not None:
            raise RuntimeError(f"Object name {name!r} is already in use")

    collection = bpy.data.collections.new(COLLECTION)
    collection[OWNER_KEY] = OWNER
    bpy.context.scene.collection.children.link(collection)

    try:
        # Plinth top sits at Z = 0.20; crate height is 0.40 (seated center Z = 0.40).
        # Deliberately seed a +0.08 BU vertical gap (center Z = 0.48).
        plinth = _tag(_make_box(bpy, collection, PLINTH_NAME, (1.0, 1.0, 0.2), (0.0, 0.0, 0.1)))
        crate = _tag(_make_box(bpy, collection, CRATE_NAME, (0.4, 0.4, 0.4), (0.0, 0.0, 0.4 + SEEDED_GAP_BU)))
        bpy.context.view_layer.update()

        digest_1, audit_1, spatial_1 = _inspect_prop(bpy, plinth, crate)
        audit_1_ok = (
            audit_1.get("ok") is True
            and audit_1["summary"]["observation_complete"] is True
            and audit_1["summary"]["status"] == "no_issues_found"
        )
        gap_bu = (spatial_1.get("clearance_bu") or {}).get("min")
        defect_detected = (
            digest_1.get("ok") is True
            and digest_1["truncated"]["total"] == 2
            and audit_1_ok
            and spatial_1.get("state") == "complete"
            and spatial_1.get("sample_assessment") == "sampled_gap"
            and gap_bu is not None
            and gap_bu > 0.01
        )

        log("=== AIBALL 3D Quickstart: Step 1 (Initial build with seeded defect) ===")
        log(f"scene_digest: {digest_1['truncated']['total']} quickstart objects found")
        log(f"mesh_audit:   status={audit_1['summary']['status']}")
        if defect_detected:
            log(f"FAIL: placement defect detected ({spatial_1['sample_assessment']}, clearance={gap_bu:.4f} BU)")
        else:
            log(f"FAIL: expected seeded gap defect was not cleanly isolated (assessment={spatial_1.get('sample_assessment')}, error={spatial_1.get('error')})")

        if not defect_detected:
            return {"defect_detected": False, "repaired_verified": False, "passed": False}

        # Apply the correction measured by spatial_map and re-verify.
        crate.location.z -= gap_bu
        bpy.context.view_layer.update()

        digest_2, audit_2, spatial_2 = _inspect_prop(bpy, plinth, crate)
        audit_2_ok = (
            audit_2.get("ok") is True
            and audit_2["summary"]["observation_complete"] is True
            and audit_2["summary"]["status"] == "no_issues_found"
        )
        final_gap = (spatial_2.get("clearance_bu") or {}).get("max")
        tolerance_bu = (spatial_2.get("tolerance") or {}).get("bu")
        repaired_verified = (
            digest_2.get("ok") is True
            and digest_2["truncated"]["total"] == 2
            and audit_2_ok
            and spatial_2.get("state") == "complete"
            and spatial_2.get("sample_assessment") == "within_tolerance"
            and final_gap is not None
            and tolerance_bu is not None
            and abs(final_gap) <= tolerance_bu
        )

        log("=== AIBALL 3D Quickstart: Step 2 (After lowering crate onto plinth) ===")
        log(f"scene_digest: {digest_2['truncated']['total']} quickstart objects found")
        log(f"mesh_audit:   status={audit_2['summary']['status']}")
        if repaired_verified:
            log(f"PASS: crate rests on plinth ({spatial_2['sample_assessment']}, clearance={final_gap:.6f} BU)")
        else:
            log(f"FAIL: post-fix verification failed (assessment={spatial_2.get('sample_assessment')}, clearance={final_gap})")

        return {
            "defect_detected": defect_detected,
            "initial_clearance_bu": gap_bu,
            "repaired_verified": repaired_verified,
            "final_clearance_bu": final_gap,
            "passed": defect_detected and repaired_verified,
        }
    finally:
        if cleanup:
            _remove_owned_collection(bpy)


if __name__ == "__main__":
    _result = run_quickstart()
    if not _result["passed"]:
        if Path(sys.executable).stem.lower().startswith("python"):
            raise SystemExit(1)
        raise RuntimeError("AIBALL 3D quickstart verification failed")
