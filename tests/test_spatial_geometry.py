# SPDX-License-Identifier: GPL-3.0-or-later
"""Architecture §5 pure geometry and units row."""

import copy
import json
import math
import unittest

from aiball3d.spatial import WorldMesh, spatial_map
from tests.spatial_fixtures import (CONTEXT, SUBJECT, SUPPORT, FakeClock,
                                    ReferenceCaster, box, combine, patch, translate)


class SpatialCase(unittest.TestCase):
    def measure(self, subject=None, support=None, request=None, **kwargs):
        subject = subject if subject is not None else box()
        support = support if support is not None else patch(SUPPORT, extent=2)
        request = request if request is not None else {
            "context": dict(CONTEXT), "subject": dict(subject.identity),
            "support": dict(support.identity)}
        self.caster = kwargs.pop("caster", ReferenceCaster(support))
        options = {"unit_system": "METRIC", "scale_length": 1.0,
                   "caster": self.caster, "clock": FakeClock()}
        options.update(kwargs)
        observed = options.pop("observed_context", CONTEXT)
        self.encoded = spatial_map(request, observed, subject, support, **options)
        result = json.loads(self.encoded)
        self.assertLessEqual(len(self.encoded.encode("utf-8")), 3072)
        return result

    def close(self, actual, expected):
        self.assertLessEqual(abs(actual - expected), 1e-9)


class GeometryTests(SpatialCase):
    def test_interior_contact_and_gaps(self):
        for gap, assessment in ((0, "within_tolerance"), (0.005, "sampled_gap"),
                                (0.05, "sampled_gap")):
            with self.subTest(gap=gap):
                r = self.measure(box(bottom=gap))
                self.assertEqual(r["state"], "complete")
                self.assertEqual(r["sample_assessment"], assessment)
                self.close(r["clearance_bu"]["min"], gap)
                self.close(r["clearance_bu"]["max"], gap)
                self.assertEqual(r["sample_counts"]["cast"], 6)

    def test_inclusive_tolerance_boundaries_and_neighbors(self):
        for sign in (-1, 1):
            for value, kind in ((0.002, "within_tolerance"),
                                (math.nextafter(0.002, 0), "within_tolerance"),
                                (math.nextafter(0.002, math.inf),
                                 "sampled_gap" if sign > 0 else "surface_above_sample")):
                with self.subTest(sign=sign, value=value):
                    r = self.measure(patch(z=sign * value))
                    self.assertEqual(r["sample_assessment"], kind)
                    self.close(r["clearance_bu"]["min"], sign * value)

    def test_world_bounds_use_every_vertex(self):
        subject = box(bottom=0.005, top=3, extent=0.5)
        subject.vertices.append((4.0, -6.0, 9.0))
        r = self.measure(subject)
        self.assertEqual(r["bounds_bu"]["subject"], {
            "min": [-0.5, -6.0, 0.005], "max": [4.0, 0.5, 9.0],
            "dimensions": [4.5, 6.5, 8.995]})

    def test_stepped_support_mixed(self):
        support = combine(SUPPORT,
                          translate(patch(SUPPORT, extent=0.75), x=-0.8),
                          translate(patch(SUPPORT, z=-0.05, extent=0.75), x=0.8))
        subject = combine(SUBJECT, translate(patch(extent=0.3), x=-0.8),
                          translate(patch(extent=0.3), x=0.8))
        r = self.measure(subject, support)
        self.assertEqual(r["sample_assessment"], "mixed")
        self.close(r["clearance_bu"]["min"], 0)
        self.close(r["clearance_bu"]["max"], 0.05)

    def test_sloped_support(self):
        support = patch(SUPPORT, extent=2)
        support = WorldMesh(support.identity, [(x, y, x / 10) for x, y, _ in support.vertices],
                            support.triangles)
        r = self.measure(support=support)
        self.assertEqual(r["sample_assessment"], "mixed")
        self.close(r["clearance_bu"]["min"], -0.05)
        self.close(r["clearance_bu"]["max"], 0.05)

    def test_embedded_subject_and_first_surface_overhang(self):
        support = combine(SUPPORT, patch(SUPPORT, z=0.1, extent=2),
                          patch(SUPPORT, z=-0.1, extent=2))
        r = self.measure(support=support)
        self.assertEqual(r["sample_assessment"], "surface_above_sample")
        self.close(r["clearance_bu"]["min"], -0.1)

    def test_thin_open_support(self):
        r = self.measure(support=patch(SUPPORT, extent=2))
        self.assertEqual(r["sample_assessment"], "within_tolerance")
        self.assertEqual(r["bounds_bu"]["support"]["dimensions"][2], 0)

    def test_all_and_partial_misses(self):
        for support, missed in ((translate(patch(SUPPORT), x=10), 6),
                                (translate(patch(SUPPORT, extent=0.75), x=0.5), 2)):
            r = self.measure(support=support)
            self.assertEqual(r["sample_assessment"], "unknown")
            self.assertEqual(r["state"], "complete")
            self.assertEqual(r["reasons"], ["ray_miss"])
            self.assertEqual(r["sample_counts"]["missed"], missed)
            self.assertEqual(r["sample_counts"]["cast"], 6)
            if missed < 6:
                self.close(r["clearance_bu"]["min"], 0)

    def test_duplicate_xy_keeps_lower_z_and_signed_zero(self):
        subject = patch()
        subject.vertices.extend([(0.0, -0.0, 0.001), (-0.0, 0.0, 0.0)])
        r = self.measure(subject)
        self.assertEqual(r["sample_counts"]["candidates"], 7)
        self.close(r["clearance_bu"]["max"], 0)
        self.assertEqual(sum(x == 0 and y == 0 for x, y, *_ in self.caster.calls), 1)

    def test_prescribed_ranks_above_32(self):
        vertices = [(float(i), float(i % 2), 0.0) for i in range(70)]
        # Degenerate triangles add no new XY candidates.
        subject = WorldMesh(SUBJECT, vertices, [(i, i, i) for i in range(70)])
        r = self.measure(subject, patch(SUPPORT, extent=100))
        expected = [i * 69 // 31 for i in range(32)]
        self.assertEqual([x for x, *_ in self.caster.calls], expected)
        self.assertEqual(r["sample_counts"]["candidates"], 70)
        self.assertEqual(r["sample_counts"]["planned"], 32)
        self.assertEqual(r["sample_assessment"], "within_tolerance")

    def test_protrusion_curved_bottom_tilted_edge_insufficient(self):
        protrusion = box(bottom=0.1)
        protrusion.vertices.append((0, 0, 0))
        curved = WorldMesh(SUBJECT, [(0, 0, 0), (-1, -1, 1), (1, -1, 1), (0, 1, 1)],
                           [(0, 1, 2), (0, 2, 3)])
        tilted = WorldMesh(SUBJECT, [(-1, -1, 0), (1, -1, 0), (1, 1, 1), (-1, 1, 1)],
                           [(0, 1, 2), (0, 2, 3)])
        for subject in (protrusion, curved, tilted):
            with self.subTest(subject=subject):
                r = self.measure(subject)
                self.assertEqual(r["sample_assessment"], "unknown")
                self.assertEqual(r["state"], "complete")
                self.assertEqual(r["reasons"], ["insufficient_coverage"])
                self.assertEqual(self.caster.calls, [])

    def test_coverage_area_threshold_strict(self):
        precision = 4 * 2**-23
        for y, covered in ((precision, False), (precision * 2, True)):
            subject = WorldMesh(SUBJECT, [(0, 0, 0), (1, 0, 0), (0, y, 0)], [(0, 0, 0)])
            r = self.measure(subject, patch(SUPPORT, extent=1))
            self.assertEqual("insufficient_coverage" not in r["reasons"], covered)

    def test_stepped_subject_measures_low_band_only(self):
        subject = combine(SUBJECT, patch(z=0.005, extent=0.3),
                          translate(patch(z=0.5, extent=0.3), x=1))
        r = self.measure(subject)
        self.assertEqual(r["sample_counts"]["candidates"], 6)
        self.close(r["clearance_bu"]["min"], 0.005)
        self.close(r["clearance_bu"]["max"], 0.005)
        self.assertTrue(all(x <= 0.3 for x, *_ in self.caster.calls))

    def test_inputs_unchanged_on_success_and_backend_failure(self):
        subject, support = box(), patch(SUPPORT, extent=2)
        before = copy.deepcopy((subject, support, CONTEXT))
        self.measure(subject, support)
        self.measure(subject, support, caster=lambda *args: float("nan"))
        self.assertEqual((subject, support, CONTEXT), before)


class UnitTests(SpatialCase):
    def test_nonunit_scale_and_imperial(self):
        for system in ("METRIC", "IMPERIAL"):
            r = self.measure(patch(z=0.05), unit_system=system, scale_length=0.1)
            self.close(r["tolerance"]["bu"], 0.02)
            self.close(r["clearance_m"]["min"], 0.005)
            self.assertEqual(r["units"], {"system": system, "metres_per_bu": 0.1})

    def test_unitless_ignores_scale(self):
        request = {"context": CONTEXT, "subject": SUBJECT, "support": SUPPORT,
                   "tolerance_bu": 0.01}
        for scale in (None, float("nan"), -1, "ignored"):
            r = self.measure(request=request, unit_system="NONE", scale_length=scale)
            self.assertEqual(r["sample_assessment"], "within_tolerance")
            self.assertIsNone(r["clearance_m"])
            self.assertIsNone(r["tolerance"]["m"])
            self.assertIsNone(r["units"]["metres_per_bu"])

    def test_invalid_scale(self):
        for scale in (None, 0, -1, True, "1", float("inf"), float("nan"), 10**400):
            with self.subTest(scale=scale):
                self.assertEqual(self.measure(scale_length=scale)["error"], "invalid_units")

    def test_unit_system_and_tolerance_compatibility(self):
        base = {"context": CONTEXT, "subject": SUBJECT, "support": SUPPORT}
        for system, extras in (("invalid", {}), ("NONE", {}),
                               ("NONE", {"tolerance_m": 0.002}),
                               ("METRIC", {"tolerance_bu": 0.002}),
                               ("METRIC", {"tolerance_m": 0}),
                               ("NONE", {"tolerance_bu": -1})):
            r = self.measure(request={**base, **extras}, unit_system=system)
            self.assertEqual(r["error"], "invalid_units")

    def test_unrepresentable_tolerance_conversions(self):
        for tolerance, scale in ((1e308, 1e-308), (5e-324, 1e308)):
            request = {"context": CONTEXT, "subject": SUBJECT, "support": SUPPORT,
                       "tolerance_m": tolerance}
            self.assertEqual(self.measure(request=request, scale_length=scale)["error"],
                             "invalid_units")

    def test_unrepresentable_clearance_conversion(self):
        request = {"context": CONTEXT, "subject": SUBJECT, "support": SUPPORT,
                   "tolerance_m": 1e308}
        r = self.measure(patch(z=10), request=request, scale_length=1e308)
        self.assertEqual(r["error"], "invalid_units")

    def test_underflowing_clearance_conversion(self):
        request = {"context": CONTEXT, "subject": SUBJECT, "support": SUPPORT,
                   "tolerance_m": 0.002}
        r = self.measure(patch(z=5e-324), request=request, scale_length=1e-308)
        self.assertEqual(r["error"], "invalid_units")
        self.assertIsNone(r["clearance_m"])

    def test_precision_floor_rejection_skips_rays(self):
        r = self.measure(translate(patch(), x=1e6), translate(patch(SUPPORT), x=1e6))
        self.assertEqual(r["precision_bu"], 0.25)
        self.assertEqual(r["reasons"], ["tolerance_below_precision"])
        self.assertEqual(r["state"], "complete")
        self.assertEqual(self.caster.calls, [])
        self.assertIsNone(r["sample_counts"]["candidates"])

    def test_precision_floor_at_one_is_inclusive(self):
        precision = 4 * 2**-23
        request = {"context": CONTEXT, "subject": SUBJECT, "support": SUPPORT,
                   "tolerance_m": precision}
        r = self.measure(patch(), patch(SUPPORT), request=request)
        self.assertEqual(r["precision_bu"], precision)
        self.assertEqual(r["sample_assessment"], "within_tolerance")


if __name__ == "__main__":
    unittest.main()
