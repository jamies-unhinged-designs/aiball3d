# SPDX-License-Identifier: GPL-3.0-or-later
"""Architecture §5 pure contract and safety row."""

import ast
import copy
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch as mock_patch

from aiball3d.spatial import WorldMesh
from aiball3d.spatial import engine
from tests.spatial_fixtures import CONTEXT, SUBJECT, SUPPORT, FakeClock, box, patch
from tests.test_spatial_geometry import SpatialCase


def request():
    return {"context": dict(CONTEXT), "subject": dict(SUBJECT), "support": dict(SUPPORT)}


class ValidationTests(SpatialCase):
    def test_invalid_request_shapes(self):
        cases = [None, [], {}, {**request(), "session_id": "unstripped"},
                 {**request(), "tolerance_m": 0.002, "tolerance_bu": 0.002}]
        for key in ("context", "subject", "support"):
            for value in (None, [], {}, {**request()[key], "extra": 1}):
                cases.append({**request(), key: value})
        for value in (True, "0.002", None, float("nan"), float("inf"), 10**400):
            cases.append({**request(), "tolerance_m": value})
        for case in cases:
            with self.subTest(case=case):
                # measure's None argument means default; call the core directly.
                if case is None:
                    r = json.loads(engine.spatial_map(None, CONTEXT, box(), patch(SUPPORT),
                                   unit_system="METRIC", scale_length=1, caster=lambda *a: 0))
                else:
                    r = self.measure(request=case)
                self.assertEqual(r["error"], "invalid_request")
                self.assertEqual(r["state"], "error")
                self.assertEqual(r["sample_counts"]["cast"], 0)

    def test_identity_and_name_validation(self):
        invalid_uids = ["", "00", "01", "-1", "+1", " 1", "1.0", "١", 1, True,
                        str(2**64), "9" * 5000]
        invalid_names = ["", "bad\0name", "\ud800", "a" * 257, "é" * 129, None, 2]
        for key, field, values in (("subject", "uid", invalid_uids),
                                   ("support", "name", invalid_names),
                                   ("context", "scene_uid", invalid_uids),
                                   ("context", "view_layer", invalid_names)):
            for value in values:
                r = request()
                r[key][field] = value
                with self.subTest(key=key, field=field, value=value):
                    self.assertEqual(self.measure(request=r)["error"], "invalid_request")

    def test_context_numeric_validation(self):
        for field, values in (("frame", [True, 1.0, -2**31 - 1, 2**31, None]),
                               ("subframe", [True, -0.01, 1.01, float("nan"), "0", 10**400])):
            for value in values:
                r = request()
                r["context"][field] = value
                self.assertEqual(self.measure(request=r)["error"], "invalid_request")

    def test_context_boundaries_and_uid_boundaries(self):
        for frame, subframe, uid in ((-2**31, 0, "0"), (2**31 - 1, 1, str(2**64 - 1))):
            r = request()
            r["context"].update(frame=frame, subframe=subframe, scene_uid=uid)
            self.assertEqual(self.measure(request=r, observed_context=r["context"])["state"],
                             "complete")

    def test_distinct_targets(self):
        for field in ("name", "uid"):
            r = request()
            r["support"][field] = r["subject"][field]
            self.assertEqual(self.measure(request=r)["error"], "invalid_request")

    def test_stale_context_each_field(self):
        for field, value in (("scene_uid", "9"), ("view_layer", "Other"),
                              ("frame", 2), ("subframe", 0.5)):
            observed = {**CONTEXT, field: value}
            r = self.measure(observed_context=observed)
            self.assertEqual(r["error"], "context_mismatch")
            self.assertEqual(self.caster.calls, [])

    def test_stale_targets_each_identity_field(self):
        for target in ("subject", "support"):
            for field, value in (("name", "Renamed"), ("uid", "12")):
                r = request()
                r[target][field] = value
                self.assertEqual(self.measure(request=r)["error"], "target_mismatch")
                self.assertEqual(self.caster.calls, [])

    def test_invalid_geometry(self):
        meshes = [WorldMesh(SUBJECT, [], [(0, 0, 0)]), WorldMesh(SUBJECT, [(0, 0, 0)], []),
                  WorldMesh(SUBJECT, "vertices", [(0, 0, 0)])]
        for vertex in ((0, 0), (0, 0, 0, 0), (True, 0, 0), ("0", 0, 0),
                       (float("nan"), 0, 0), (float("inf"), 0, 0),
                       (engine.FLOAT32_MAX * 2, 0, 0), (10**400, 0, 0)):
            meshes.append(WorldMesh(SUBJECT, [vertex], [(0, 0, 0)]))
        for tri in ((-1, 0, 0), (0, 0, 1), (0, 0), (True, 0, 0), (0.0, 0, 0), "000"):
            meshes.append(WorldMesh(SUBJECT, [(0, 0, 0)], [tri]))
        for mesh in meshes:
            with self.subTest(mesh=mesh):
                r = self.measure(mesh)
                self.assertEqual(r["error"], "invalid_geometry")
                self.assertEqual(self.caster.calls, [])

    def test_unsupported_geometry_seam(self):
        r = json.loads(engine.spatial_map(request(), CONTEXT, object(), patch(SUPPORT),
                       unit_system="METRIC", scale_length=1, caster=lambda *a: 0))
        self.assertEqual(r["error"], "unsupported_geometry")

    def test_invalid_ray_limits(self):
        support = patch(SUPPORT, z=engine.FLOAT32_MAX)
        r = self.measure(support=support)
        self.assertEqual(r["error"], "invalid_geometry")
        self.assertEqual(self.caster.calls, [])

    def test_backend_bad_hits(self):
        for hit in (True, "0", [], float("nan"), float("inf"), 10**400, 0.1, -0.1):
            with self.subTest(hit=hit):
                r = self.measure(caster=lambda *args: hit)
                self.assertEqual(r["error"], "backend_error")
                self.assertEqual(r["sample_assessment"], "unknown")
                self.assertEqual(r["sample_counts"]["cast"], 1)

    def test_backend_exception_preserves_observations(self):
        calls = []

        def caster(*args):
            calls.append(args)
            if len(calls) == 3:
                raise RuntimeError("untrusted backend exception must not leak")
            return 0

        r = self.measure(caster=caster)
        self.assertEqual(r["error"], "backend_error")
        self.assertEqual(r["sample_counts"]["within_tolerance"], 2)
        self.assertEqual(r["sample_counts"]["cast"], 3)
        self.assertEqual(r["clearance_bu"], {"min": 0, "max": 0})
        self.assertNotIn("untrusted", self.encoded)


class LimitsTests(SpatialCase):
    def test_over_limit_sizes_before_scan(self):
        for subject, support in (
                (WorldMesh(SUBJECT, [(0, 0, 0)], [None] * 25001), patch(SUPPORT)),
                (box(), WorldMesh(SUPPORT, [(0, 0, 0)], [None] * 25001)),
                (WorldMesh(SUBJECT, [None] * 49997, [(0, 0, 0)]), patch(SUPPORT))):
            r = self.measure(subject, support)
            self.assertEqual(r["state"], "partial")
            self.assertEqual(r["reasons"], ["geometry_limit"])
            self.assertIsNone(r["error"])
            self.assertEqual(self.caster.calls, [])

    def test_exact_geometry_limits_are_allowed(self):
        # Reach the combined vertex/loop and per-mesh triangle maxima. The
        # nonempty support makes the 75k candidate cap redundant here.
        subject = WorldMesh(SUBJECT, patch().vertices + [(0, 0, 0)] * 49992,
                            [(0, 1, 2)] * 25000)
        support = WorldMesh(SUPPORT, patch(SUPPORT, extent=2).vertices,
                            [(0, 1, 2)] * 25000)
        r = self.measure(subject, support, caster=lambda *args: 0)
        self.assertEqual(r["state"], "complete")
        self.assertNotIn("geometry_limit", r["reasons"])
        self.assertLessEqual(r["sample_counts"]["cast"], 32)

    def test_expired_adapter_budget_and_elapsed_cap(self):
        for elapsed, expected in ((2, 2000), (3.1259, 3125), (1e20, 2**31 - 1)):
            r = self.measure(clock=FakeClock(elapsed), start_time=0)
            self.assertEqual(r["state"], "partial")
            self.assertEqual(r["reasons"], ["deadline"])
            self.assertEqual(r["elapsed_ms"], expected)
            self.assertEqual(self.caster.calls, [])

    def test_deadline_during_geometry_scan(self):
        class Clock:
            calls = 0

            def __call__(self):
                self.calls += 1
                return 2 if self.calls >= 5 else 0

        r = self.measure(clock=Clock())
        self.assertEqual(r["state"], "partial")
        self.assertEqual(r["reasons"], ["deadline"])
        self.assertEqual(self.caster.calls, [])

    def test_deadline_between_samples_retains_hits_and_misses(self):
        clock = FakeClock()
        calls = []

        def caster(*args):
            calls.append(args)
            clock.value += 1
            return 0 if len(calls) == 1 else None

        r = self.measure(clock=clock, caster=caster)
        self.assertEqual(r["state"], "partial")
        self.assertEqual(r["sample_assessment"], "unknown")
        self.assertEqual(r["reasons"], ["ray_miss", "deadline"])
        self.assertEqual(r["sample_counts"]["cast"], 2)
        self.assertEqual(r["sample_counts"]["within_tolerance"], 1)
        self.assertEqual(r["sample_counts"]["missed"], 1)
        self.assertEqual(r["elapsed_ms"], 2000)

    def test_blocking_last_ray_exhausts_budget(self):
        clock = FakeClock()
        calls = []

        def caster(*args):
            calls.append(args)
            if len(calls) == 6:
                clock.value = 2.01
            return 0

        r = self.measure(clock=clock, caster=caster)
        self.assertEqual(r["state"], "partial")
        self.assertEqual(r["sample_counts"]["cast"], 6)
        self.assertEqual(r["sample_assessment"], "unknown")

    def test_invalid_clock(self):
        for clock, start in ((lambda: True, None), (lambda: float("nan"), None),
                              (FakeClock(), 1), (FakeClock(), float("inf"))):
            r = self.measure(clock=clock, start_time=start)
            self.assertEqual(r["error"], "backend_error")

    def test_adapter_elapsed_time_consumes_remaining_budget(self):
        clock = FakeClock(1.5)
        calls = []

        def caster(*args):
            calls.append(args)
            clock.value += 0.25
            return 0

        r = self.measure(clock=clock, start_time=0, caster=caster)
        self.assertEqual(r["state"], "partial")
        self.assertEqual(r["elapsed_ms"], 2000)
        self.assertEqual(len(calls), 2)

    def test_nonmonotonic_clock_is_backend_error(self):
        values = iter([1, 0, 0])
        r = self.measure(clock=lambda: next(values))
        self.assertEqual(r["error"], "backend_error")


class SerializationTests(SpatialCase):
    def test_exact_contract_keys_and_encoding(self):
        r = self.measure()
        self.assertEqual(set(r), {"schema", "state", "sample_assessment", "context", "subject",
                         "support", "units", "tolerance", "precision_bu", "bounds_bu", "method",
                         "sample_counts", "clearance_bu", "clearance_m", "elapsed_ms", "reasons",
                         "error", "omitted"})
        self.assertEqual(r["schema"], "aiball3d.spatial_map/1")
        self.assertEqual(r["method"], "lowest_band_xy_samples")
        self.assertEqual(self.encoded, json.dumps(r, ensure_ascii=False, allow_nan=False,
                                                separators=(",", ":")))

    def test_multibyte_and_escaped_names_truncate_preserving_ids_counts(self):
        for name in ("\x01" * 256, "é" * 32 + "\x02" * 192):
            r = request()
            r["context"]["view_layer"] = name
            r["subject"]["name"] = name[:-1] + "a"
            r["support"]["name"] = name[:-1] + "b"
            subject = WorldMesh(r["subject"], box().vertices, box().triangles)
            support = WorldMesh(r["support"], patch(SUPPORT, extent=2).vertices,
                                patch(SUPPORT).triangles)
            result = self.measure(subject, support, request=r, observed_context=r["context"])
            self.assertIn("names", result["omitted"])
            self.assertIsNone(result["context"]["view_layer"])
            self.assertIsNone(result["subject"]["name"])
            self.assertIsNone(result["support"]["name"])
            self.assertEqual(result["subject"]["uid"], "2")
            self.assertEqual(result["support"]["uid"], "3")
            self.assertEqual(result["context"]["scene_uid"], "1")
            self.assertEqual(result["sample_counts"]["cast"], 6)
            self.assertEqual(result["sample_assessment"], "within_tolerance")

    def test_utf8_names_preserved_when_they_fit(self):
        r = request()
        r["context"]["view_layer"] = "世界"
        result = self.measure(request=r, observed_context=r["context"])
        self.assertEqual(result["context"]["view_layer"], "世界")
        self.assertIn("世界", self.encoded)
        self.assertEqual(result["omitted"], [])

    def test_bounds_fallback_keeps_semantic_envelope(self):
        # Valid v1 numbers fit after dropping names at 3072. Exercise the
        # defensive second drop by reducing only the encoder's byte budget.
        original = self.measure()
        without_bounds = copy.deepcopy(original)
        without_bounds["context"]["view_layer"] = None
        without_bounds["subject"]["name"] = None
        without_bounds["support"]["name"] = None
        without_bounds["bounds_bu"] = None
        without_bounds["omitted"] = ["names", "bounds_bu"]
        cap = len(json.dumps(without_bounds, separators=(",", ":")).encode())
        with mock_patch.object(engine, "MAX_BYTES", cap):
            text = engine._encode(copy.deepcopy(original))
        reduced = json.loads(text)
        self.assertEqual(reduced, without_bounds)
        self.assertEqual(reduced["sample_counts"], original["sample_counts"])

    def test_maximum_finite_envelope_fits_after_drops(self):
        r = self.measure()
        for identity in (r["subject"], r["support"]):
            identity.update(name="\x01" * 256, uid=str(2**64 - 1))
        r["context"].update(view_layer="\x01" * 256, scene_uid=str(2**64 - 1),
                            frame=-2**31, subframe=0.9999999999999999)
        for bounds in r["bounds_bu"].values():
            for key in bounds:
                bounds[key] = [1.2345678901234567e38] * 3
        r["precision_bu"] = 1.2345678901234567e31
        r["tolerance"] = dict.fromkeys(("bu", "m"), 1.2345678901234567e308)
        r["units"]["metres_per_bu"] = 1.2345678901234567e308
        r["clearance_bu"] = r["clearance_m"] = {"min": -1.2345678901234567e308,
                                                "max": 1.2345678901234567e308}
        r["elapsed_ms"] = 2**31 - 1
        r["sample_counts"].update(candidates=75000, planned=32, cast=32)
        encoded = engine._encode(r)
        self.assertLessEqual(len(encoded.encode()), 3072)
        self.assertIn("names", json.loads(encoded)["omitted"])


class ImportGuardTests(unittest.TestCase):
    def test_ast_import_guard_pure_package_and_parent_initializers(self):
        root = Path(__file__).resolve().parents[1]
        files = list((root / "aiball3d/spatial").rglob("*.py"))
        files += [root / "aiball3d/__init__.py"]
        forbidden = {"bpy", "bmesh", "mathutils"}
        for path in files:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                names = []
                if isinstance(node, ast.Import):
                    names = [alias.name.split(".")[0] for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0:
                    names = [(node.module or "").split(".")[0]]
                for name in names:
                    self.assertNotIn(name, forbidden, (path, node.lineno))
                    self.assertIn(name, sys.stdlib_module_names, (path, node.lineno))
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    self.assertNotIn(node.func.id, {"__import__", "eval", "exec"}, path)

    def test_import_without_site_packages_or_blender(self):
        root = Path(__file__).resolve().parents[1]
        run = subprocess.run([sys.executable, "-S", "-B", "-c",
                              "from aiball3d.spatial import WorldMesh, spatial_map; "
                              "import sys; assert not {'bpy','bmesh','mathutils'} & sys.modules.keys()"],
                             cwd=root, capture_output=True, text=True, timeout=10)
        self.assertEqual(run.returncode, 0, run.stderr)


if __name__ == "__main__":
    unittest.main()
