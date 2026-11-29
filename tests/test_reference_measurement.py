# SPDX-License-Identifier: GPL-3.0-or-later
"""Reference interpretation contract, uncertainty and geometry-consumer seam."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from aiball3d.reference_assertions import summarize_reference_verification
from aiball3d.reference_measurement import build_spec, resolve_target, spec_json


def observation(identifier, target, value, *, view="profile", unit="source",
                status="observed", confidence=0.8):
    return dict(id=identifier, target=target, value=value, unit=unit, view=view,
                status=status, confidence=confidence, evidence=["landmark endpoints in " + str(view)])


def fixture():
    return {
        "schema": "aiball3d.reference_observations", "version": 1, "object_class": "prop",
        "reference": {"id": "synthetic", "layout": "profile above plan"},
        "views": [dict(id=name, kind=name.upper(), projection="orthographic", location=name,
                       orientation="right +X; up +Z or down +Y", length_source=length,
                       evidence=["overall length endpoints"]) for name, length in (("profile", 400), ("plan", 800))],
        "owner_length_m": {"value": 9, "evidence": ["owner overall length"]},
        "tolerance": {"absolute_normalized": 5, "relative": 0.02},
        "observations": [observation("length", "overall.length", 400),
                         observation("width", "overall.width", 200, view="plan"),
                         observation("height", "overall.height", 80),
                         observation("landmark", "landmarks.front.x", 400)],
    }


class ReferenceMeasurementTests(unittest.TestCase):
    def test_independent_cross_view_evidence_conflicts_and_corrections(self):
        data = fixture()
        data["views"][0]["orientation"] = "right +X, up +Z; rear x=20, front x=420"
        data["views"][1]["orientation"] = "right +X, down +Y; rear x=40, front x=840"
        data["views"] += [
            dict(id="front", kind="FRONT", projection="orthographic", location="right",
                 orientation="left +Y, up +Z", length_source=600,
                 evidence=["shared 250-unit width spans 150 px; transferred length span 600 px"]),
            dict(id="rear", kind="REAR", projection="orthographic", location="left",
                 orientation="right +Y, up +Z", length_source=1000,
                 evidence=["shared 250-unit width spans 250 px; transferred length span 1000 px"]),
        ]
        data["observations"] = [
            observation("profile_length", "overall.length", 400, confidence=0.9),
            observation("plan_length", "overall.length", 800, view="plan"),
            observation("owner_length", "overall.length", 9, view=None, unit="m"),
            observation("profile_front", "landmarks.front.x", 400),
            observation("plan_front", "landmarks.front.x", 800, view="plan"),
            observation("profile_rear", "landmarks.rear.x", 0),
            observation("plan_rear", "landmarks.rear.x", 0, view="plan"),
            observation("plan_width", "overall.width", 200, view="plan", confidence=0.9),
            observation("front_width", "overall.width", 180, view="front", confidence=0.7),
            observation("rear_width", "overall.width", 250, view="rear"),
            observation("profile_height", "overall.height", 80, confidence=0.9),
            observation("front_height", "overall.height", 120, view="front"),
            observation("rear_height", "overall.height", 260, view="rear", confidence=0.6),
            observation("front_left", "landmarks.left.y", 60, view="front", confidence=0.7),
            observation("rear_left", "landmarks.left.y", -100, view="rear", confidence=0.9),
        ]
        data["observations"][-2]["evidence"] = ["incorrectly treated front image right as +Y: 60 px"]
        data["observations"][-1]["evidence"] = ["rear image left from centreline: -100 px"]
        bad = build_spec(data)
        conflicts = {c["target"]: c for c in bad["conflicts"]}
        self.assertEqual(set(conflicts), {"overall.width", "overall.height", "landmarks.left.y"})
        for target in conflicts:
            self.assertIsNone(bad["measurements"][target]["value"])
        self.assertEqual(conflicts["landmarks.left.y"]["pairs"], [["front_left", "rear_left"]])
        self.assertEqual(bad["measurements"]["landmarks.rear.x"]["value"], 0)
        self.assertEqual(bad["measurements"]["landmarks.front.x"]["value"], 1000)
        self.assertEqual(bad["physical_scale"]["metres_per_normalized_unit"], 0.009)

        # Explicit selection is provisional and retains every conflicting alternative.
        data["choices"] = {"overall.width": {"observation": "plan_width", "rationale": "plan silhouette"}}
        chosen = build_spec(data)
        self.assertTrue(chosen["measurements"]["overall.width"]["provisional"])
        self.assertEqual(chosen["conflicts"], bad["conflicts"])
        self.assertEqual(chosen["measurements"]["overall.width"]["observations"],
                         ["front_width", "plan_width", "rear_width"])

        del data["choices"]
        by_id = {o["id"]: o for o in data["observations"]}
        by_id["front_width"]["value"] = 150
        by_id["rear_height"]["value"] = 200
        by_id["front_left"].update(value=-60, evidence=["front image right is -Y: -60 px"])
        corrected = build_spec(data)
        self.assertEqual(corrected["conflicts"], [])
        for target, value in (("overall.width", 250), ("overall.height", 200),
                              ("landmarks.left.y", -100)):
            self.assertEqual(corrected["measurements"][target]["value"], value)
        self.assertEqual(corrected["measurements"]["overall.width"]["selected_observation"], "plan_width")
        obs = {o["id"]: o for o in corrected["observations"]}
        self.assertEqual((obs["front_left"]["view"], obs["front_left"]["confidence"],
                          obs["front_left"]["evidence"]),
                         ("front", 0.7, ["front image right is -Y: -60 px"]))
        self.assertEqual(corrected["views"], sorted(data["views"], key=lambda v: v["id"]))

    def test_uncalibrated_end_view_and_unresolved_alternative_remain_unknown(self):
        data = fixture()
        data["views"].append(dict(id="end", kind="FRONT", projection="orthographic", location="right",
                                  orientation="left +Y, up +Z", length_source=None,
                                  evidence=["no measured shared dimension for scale transfer"]))
        data["observations"] += [
            observation("end_width", "overall.width", 90, view="end"),
            observation("end_tip", "landmarks.tip.y", -20, view="end"),
            observation("tip_unknown", "landmarks.tip.y", None, view="end", unit="normalized",
                        status="unresolved", confidence=0),
        ]
        spec = build_spec(data)
        obs = {o["id"]: o for o in spec["observations"]}
        self.assertEqual(spec["measurements"]["overall.width"]["value"], 250)
        self.assertEqual(spec["measurements"]["overall.width"]["observations"], ["end_width", "width"])
        self.assertIsNone(spec["measurements"]["landmarks.tip.y"]["value"])
        self.assertEqual(spec["measurements"]["landmarks.tip.y"]["status"], "unresolved")
        self.assertEqual((obs["end_tip"]["value"], obs["end_tip"]["normalized_value"]), (-20, None))
        self.assertIsNone(obs["tip_unknown"]["normalized_value"])
        self.assertIn({"code": "no_length_calibration", "view": "end"}, spec["warnings"])
        self.assertIn({"code": "unscaled_observation", "observation": "end_tip"}, spec["warnings"])
        data["choices"] = {"landmarks.tip.y": {"observation": "end_tip", "rationale": "unsupported scale"}}
        with self.assertRaises(ValueError):
            build_spec(data)
        data["views"][-1]["length_source"] = 0
        with self.assertRaises(ValueError):
            build_spec(data)

    def test_normalization_and_coordinate_consumer(self):
        spec = build_spec(fixture())
        m = spec["measurements"]
        self.assertEqual([m["overall." + k]["value"] for k in ("length", "width", "height")], [1000, 250, 200])
        self.assertEqual(m["landmarks.front.x"]["value"], 1000)
        self.assertEqual(spec["coordinates"]["handedness"], "left")
        self.assertEqual(spec["coordinates"]["x"], "toward_bow_or_front")
        self.assertEqual(spec["coordinates"]["y"], "toward_starboard_or_right")
        self.assertEqual(spec["coordinates"]["z"], "up")
        self.assertEqual(spec["coordinates"]["origin"], "stern_or_rear_at_baseline")
        self.assertEqual(spec["coordinates"]["profile_and_plan_front"], "right")
        self.assertTrue(spec["normalization"]["length_evidence_available"])

    def test_physical_scale_uses_only_owner_length(self):
        data = fixture()
        data["observations"].append(observation("owner_width", "overall.width", 3.5, view=None, unit="m"))
        spec = build_spec(data)
        self.assertEqual(spec["physical_scale"]["metres_per_normalized_unit"], 0.009)
        self.assertEqual(spec["physical_scale"]["owner_length_m"], data["owner_length_m"])
        self.assertIsNone(spec["measurements"]["overall.width"]["value"])
        self.assertEqual(len(spec["conflicts"]), 1)
        self.assertAlmostEqual(next(o for o in spec["observations"] if o["id"] == "owner_width")["normalized_value"], 3500 / 9)

    def test_owner_lengths_and_uncertainty_survive_spec_roundtrip(self):
        for length in (1.2, 1.237):
            with self.subTest(owner_length_m=length):
                data = fixture()
                data["owner_length_m"] = {"value": length, "evidence": ["owner supplied exact length"]}
                data["observations"] += [
                    observation("owner_length", "overall.length", length, view=None, unit="m"),
                    observation("width_alternative", "overall.width", 400, view="plan"),
                    observation("height_unknown", "overall.height", None, unit="normalized", status="unresolved"),
                    observation("tip_unknown", "landmarks.tip.z", None, unit="normalized", status="unresolved"),
                ]
                data["choices"] = {"overall.width": {"observation": "width", "rationale": "provisional view"}}
                spec = json.loads(spec_json(data))
                self.assertEqual(spec["physical_scale"]["owner_length_m"], data["owner_length_m"])
                self.assertAlmostEqual(spec["physical_scale"]["metres_per_normalized_unit"], length / 1000)
                self.assertEqual(spec["normalization"]["overall_length"], 1000)
                self.assertEqual(spec["measurements"]["overall.length"]["value"], 1000)
                obs = {o["id"]: o for o in spec["observations"]}
                self.assertAlmostEqual(obs["owner_length"]["normalized_value"], 1000)
                self.assertEqual(obs["owner_length"]["evidence"], data["observations"][4]["evidence"])
                self.assertEqual(spec["conflicts"][0]["target"], "overall.width")
                self.assertEqual(set(spec["measurements"]["overall.width"]["observations"]), {"width", "width_alternative"})
                self.assertTrue(spec["measurements"]["overall.width"]["provisional"])
                self.assertIsNone(obs["height_unknown"]["normalized_value"])
                self.assertIsNone(spec["measurements"]["landmarks.tip.z"]["value"])

    def test_agreeing_views_preserve_both_confidences_without_averaging(self):
        data = fixture()
        data["observations"].append(observation("height_plan", "overall.height", 162, view="plan", confidence=0.95))
        spec = build_spec(data)
        self.assertEqual(spec["conflicts"], [])
        self.assertEqual(spec["measurements"]["overall.height"]["value"], 202.5)
        self.assertEqual(spec["measurements"]["overall.height"]["confidence"], 0.95)
        self.assertEqual({o["id"]: o["confidence"] for o in spec["observations"]}["height"], 0.8)

    def test_conflict_unresolved_then_explicit_provisional_choice(self):
        data = fixture()
        data["observations"].append(observation("tall", "overall.height", 240, view="plan", confidence=0.2))
        unresolved = build_spec(data)
        self.assertEqual(unresolved["measurements"]["overall.height"]["status"], "unresolved")
        self.assertIsNone(unresolved["measurements"]["overall.height"]["value"])
        self.assertEqual(unresolved["conflicts"][0]["pairs"], [["height", "tall"]])
        data["choices"] = {"overall.height": {"observation": "height", "rationale": "profile shows height most clearly"}}
        chosen = build_spec(data)
        self.assertEqual(chosen["conflicts"], unresolved["conflicts"])
        self.assertTrue(chosen["measurements"]["overall.height"]["provisional"])
        self.assertEqual(chosen["measurements"]["overall.height"]["value"], 200)
        self.assertEqual(chosen["observations"], unresolved["observations"])

    def test_all_pairs_checked_not_only_first_view(self):
        data = fixture()
        data["tolerance"] = {"absolute_normalized": 10, "relative": 0}
        data["observations"] += [observation("b", "features.gap.width", 4, unit="normalized"),
                                 observation("a", "features.gap.width", 10, unit="normalized"),
                                 observation("c", "features.gap.width", 16, unit="normalized")]
        self.assertEqual(build_spec(data)["conflicts"][0]["pairs"], [["b", "c"]])

    def test_contradictory_length_is_retained_without_changing_calibration(self):
        data = fixture()
        data["observations"].append(observation("alternative_length", "overall.length", 480))
        spec = build_spec(data)
        self.assertEqual(spec["normalization"]["overall_length"], 1000)
        self.assertIsNone(spec["measurements"]["overall.length"]["value"])
        self.assertEqual(spec["conflicts"][0]["pairs"], [["alternative_length", "length"]])
        data["choices"] = {"overall.length": {"observation": "length", "rationale": "outer reference bounds chosen"}}
        self.assertEqual(build_spec(data)["measurements"]["overall.length"]["value"], 1000)
        data["choices"]["overall.length"]["observation"] = "alternative_length"
        with self.assertRaises(ValueError):
            build_spec(data)

    def test_explicit_absolute_and_relative_tolerances(self):
        for tolerance, extra, conflict in (({"absolute_normalized": 5, "relative": 0}, 205, False),
                                           ({"absolute_normalized": 5, "relative": 0}, 206, True),
                                           ({"absolute_normalized": 0, "relative": 0.1}, 220, False)):
            with self.subTest(tolerance=tolerance, extra=extra):
                data = fixture()
                data["tolerance"] = tolerance
                data["observations"].append(observation("other", "overall.height", extra, unit="normalized"))
                self.assertEqual(bool(build_spec(data)["conflicts"]), conflict)

    def test_missing_ambiguous_and_inferred_values(self):
        data = fixture()
        data["observations"] = [observation("unknown", "landmarks.tip.z", None, unit="normalized", status="unresolved", confidence=0),
                                observation("guess", "features.block.width", 50, unit="normalized", status="inferred", confidence=0.3)]
        spec = build_spec(data)
        for target in ("overall.length", "overall.width", "overall.height", "landmarks.tip.z"):
            self.assertIsNone(spec["measurements"][target]["value"])
        self.assertFalse(spec["normalization"]["length_evidence_available"])
        self.assertEqual(spec["measurements"]["features.block.width"]["status"], "inferred")
        self.assertEqual(spec["measurements"]["features.block.width"]["confidence"], 0.3)
        self.assertNotIn("landmarks.tip.x", spec["measurements"])

    def test_missing_calibration_preserves_raw_values(self):
        data = fixture()
        data["views"][0]["length_source"] = None
        spec = build_spec(data)
        self.assertIsNone(spec["measurements"]["overall.length"]["value"])
        self.assertFalse(spec["normalization"]["length_evidence_available"])
        self.assertEqual(next(o for o in spec["observations"] if o["id"] == "length")["value"], 400)
        self.assertIn("no_length_calibration", [w["code"] for w in spec["warnings"]])
        # Even an owner physical length cannot calibrate drawing pixels.
        self.assertEqual(spec["physical_scale"]["metres_per_normalized_unit"], 0.009)

    def test_cross_view_ambiguous_landmark_keeps_all_evidence(self):
        data = fixture()
        data["views"].append(dict(id="end", kind="FRONT", projection="orthographic",
                                  location="right", orientation="image right is -Y",
                                  length_source=None, evidence=["scale transfer unavailable"]))
        data["observations"] += [
            observation("plan_mark", "landmarks.mark.y", -80, view="plan", confidence=0.9),
            observation("profile_mark", "landmarks.mark.y", 40, confidence=0.7),
            observation("end_mark", "landmarks.mark.y", -20, view="end", confidence=0.8),
            observation("ambiguous_mark", "landmarks.mark.y", None, view="end",
                        unit="normalized", status="unresolved", confidence=0),
        ]
        data["choices"] = {"landmarks.mark.y": {"observation": "plan_mark", "rationale": "plan silhouette"}}
        spec = json.loads(spec_json(data))
        measurement = spec["measurements"]["landmarks.mark.y"]
        self.assertEqual((measurement["value"], measurement["selected_observation"], measurement["provisional"]),
                         (-100, "plan_mark", True))
        self.assertEqual(measurement["observations"], ["ambiguous_mark", "end_mark", "plan_mark", "profile_mark"])
        self.assertEqual(spec["conflicts"], [{"target": "landmarks.mark.y",
                                               "pairs": [["plan_mark", "profile_mark"]],
                                               "observations": measurement["observations"]}])
        retained = {o["id"]: o for o in spec["observations"]}
        for original in data["observations"][-4:]:
            self.assertEqual({k: retained[original["id"]][k] for k in original}, original)
        self.assertIsNone(retained["end_mark"]["normalized_value"])
        self.assertIsNone(retained["ambiguous_mark"]["normalized_value"])
        self.assertIn({"code": "unscaled_observation", "observation": "end_mark"}, spec["warnings"])
        for unusable in ("end_mark", "ambiguous_mark"):
            data["choices"]["landmarks.mark.y"]["observation"] = unusable
            with self.subTest(choice=unusable), self.assertRaises(ValueError):
                build_spec(data)

    def test_calibration_is_per_view_and_mirrored_coordinates_are_signed(self):
        data = fixture()
        data["views"][1]["orientation"] = "image left +Y, image right -Y"
        data["observations"] += [
            observation("profile_y", "landmarks.edge.y", -40, confidence=0.9),
            observation("plan_y", "landmarks.edge.y", -80, view="plan", confidence=0.8),
        ]
        agreed = build_spec(data)
        self.assertEqual(agreed["measurements"]["landmarks.edge.y"]["value"], -100)
        self.assertEqual(agreed["conflicts"], [])
        # Changing only the plan calibration changes only plan source conversions;
        # orientation is retained evidence, not an automatic sign correction.
        data["views"][1]["length_source"] = 400
        changed = build_spec(data)
        obs = {o["id"]: o for o in changed["observations"]}
        self.assertEqual((obs["profile_y"]["normalized_value"], obs["plan_y"]["normalized_value"]), (-100, -200))
        self.assertEqual(changed["conflicts"][0]["pairs"], [["plan_y", "profile_y"]])
        self.assertIsNone(changed["measurements"]["landmarks.edge.y"]["value"])
        self.assertEqual(next(v for v in changed["views"] if v["id"] == "plan")["orientation"],
                         "image left +Y, image right -Y")

    def test_nonpositive_overall_dimensions_rejected_in_each_unit(self):
        for target in ("overall.length", "overall.width", "overall.height"):
            for unit, view in (("source", "plan"), ("normalized", None), ("m", None)):
                for value in (0, -1):
                    with self.subTest(target=target, unit=unit, value=value):
                        data = fixture()
                        data["observations"].append(observation("invalid", target, value, unit=unit, view=view))
                        with self.assertRaisesRegex(ValueError, "overall dimensions must be positive"):
                            build_spec(data)

    def test_missing_owner_scale_and_metric_observation(self):
        data = fixture()
        data["owner_length_m"] = None
        data["observations"].append(observation("metric", "features.block.width", 2, unit="m", view=None))
        spec = build_spec(data)
        self.assertIsNone(spec["physical_scale"]["metres_per_normalized_unit"])
        self.assertIsNone(spec["measurements"]["features.block.width"]["value"])
        self.assertEqual(spec["measurements"]["overall.length"]["value"], 1000)

    def test_qualitative_issues_and_provenance_survive(self):
        data = fixture()
        data["issues"] = [{"id": "shape", "targets": ["overall.height"], "observations": ["height"],
                           "evidence": ["incompatible outline in oblique view"]}]
        spec = build_spec(data)
        self.assertEqual(spec["issues"], data["issues"])
        self.assertEqual(spec["views"], sorted(data["views"], key=lambda v: v["id"]))
        self.assertEqual(next(o for o in spec["observations"] if o["id"] == "height")["evidence"], data["observations"][2]["evidence"])

    def test_configurable_class_plausibility_warns_without_alteration(self):
        data = fixture()
        data["plausibility_profiles"] = {"vessel": [{"id": "LB", "numerator": "overall.length", "denominator": "overall.width", "min": 2, "max": 3}]}
        self.assertEqual(build_spec(data)["warnings"], [])
        data["object_class"] = "vessel"
        spec = build_spec(data)
        self.assertEqual(spec["warnings"][0]["code"], "plausibility_outside_bounds")
        self.assertEqual(spec["warnings"][0]["ratio"], 4)
        self.assertEqual(spec["measurements"]["overall.width"]["value"], 250)
        data["observations"] = []
        self.assertIn("plausibility_unassessed", [w["code"] for w in build_spec(data)["warnings"]])

    def test_deterministic_nonmutating_output(self):
        data = fixture()
        original = deepcopy(data)
        first = spec_json(data)
        self.assertEqual(data, original)
        data["observations"].reverse()
        data["views"].reverse()
        self.assertEqual(first, spec_json(data))
        self.assertEqual(json.loads(first)["schema"], "aiball3d.reference_spec")

    def test_invalid_nonfinite_and_overflow_values(self):
        for value in (True, "1", float("nan"), float("inf"), -float("inf"), 10 ** 10000):
            with self.subTest(value_type=type(value).__name__):
                data = fixture()
                data["observations"][1]["value"] = value
                with self.assertRaises(ValueError):
                    build_spec(data)
        data = fixture()
        data["views"][1]["length_source"] = 1e-308
        data["observations"][1]["value"] = 1e308
        with self.assertRaises(ValueError):
            build_spec(data)
        data["views"][1]["length_source"] = 1e308
        data["observations"][1]["value"] = 1e-308
        with self.assertRaises(ValueError):
            build_spec(data)

    def test_invalid_schema_references_and_semantics(self):
        mutations = [lambda d: d.update(version=True), lambda d: d.update(schema="other"),
                     lambda d: d.update(extra=1), lambda d: d["reference"].update(layout=""),
                     lambda d: d["observations"][0].update(value=399, unit="normalized"),
                     lambda d: d["observations"][0].update(value=0),
                     lambda d: d["views"][0].update(length_source=0),
                     lambda d: d["views"][0].update(projection="perspective"),
                     lambda d: d["owner_length_m"].update(value=-9),
                     lambda d: d["tolerance"].update(relative=1),
                     lambda d: d["observations"].append(deepcopy(d["observations"][0])),
                     lambda d: d["observations"][0].update(view="missing"),
                     lambda d: d["observations"][0].update(view=None),
                     lambda d: d["observations"][0].update(target="bad.path"),
                     lambda d: d["observations"][0].update(confidence=1.1),
                     lambda d: d["observations"][0].update(value=None),
                     lambda d: d["observations"][0].update(status="unresolved"),
                     lambda d: d["observations"][0].update(evidence=[]),
                     lambda d: d.update(choices={"overall.height": {"observation": "width", "rationale": "wrong target"}}),
                     lambda d: d.update(issues=[{"id": "bad", "targets": ["overall.length"], "observations": ["missing"], "evidence": ["issue"]}])]
        for index, mutate in enumerate(mutations):
            with self.subTest(index=index):
                data = fixture()
                mutate(data)
                with self.assertRaises(ValueError):
                    build_spec(data)

    def test_cli_roundtrip_rejects_duplicate_keys_and_preserves_output_on_error(self):
        script = Path(__file__).resolve().parents[1] / "aiball3d/reference_measurement.py"
        with tempfile.TemporaryDirectory() as directory:
            source, output = (Path(directory) / name for name in ("observations.json", "spec.json"))
            source.write_text(json.dumps(fixture()), encoding="utf-8")
            command = [sys.executable, "-S", "-B", str(script), str(source), str(output)]
            run = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(output.read_text(), spec_json(fixture()))
            source.write_text('{"schema":1,"schema":2}')
            self.assertEqual(subprocess.run(command, capture_output=True).returncode, 2)
            self.assertEqual(output.read_text(), spec_json(fixture()))
            command[-1] = str(source)
            self.assertEqual(subprocess.run(command, capture_output=True).returncode, 2)

    def test_target_semantics_aliases_and_endpoint_span_checks(self):
        data = fixture()
        data["observations"] += [
            observation("leg_rear", "landmarks.front_leg_rear.x", 360),
            observation("leg_front", "landmarks.front_leg_front.x", 400),
            observation("leg_w", "features.leg.width", 40),
            observation("top_under", "landmarks.top_underside.z", 70),
        ]
        data["target_semantics"] = {
            "features.leg.width": {
                "kind": "span",
                "axis": "X",
                "description": "Fore-aft leg thickness in profile",
                "aliases": ["features.front_leg.length", "features.leg.thickness"],
                "endpoints": ["landmarks.front_leg_rear.x", "landmarks.front_leg_front.x"],
            },
            "landmarks.top_underside.z": {
                "kind": "coordinate",
                "axis": "Z",
                "description": "Tabletop underside elevation",
                "aliases": ["landmarks.underside.z"],
            },
        }
        spec = build_spec(data)
        self.assertEqual(spec["target_semantics"]["features.leg.width"]["aliases"],
                         ["features.front_leg.length", "features.leg.thickness"])
        self.assertEqual(resolve_target(spec, "features.front_leg.length"), "features.leg.width")
        self.assertEqual(resolve_target(spec, "landmarks.underside.z"), "landmarks.top_underside.z")
        self.assertEqual(resolve_target(spec, "overall.length"), "overall.length")
        with self.assertRaises(ValueError):
            resolve_target(spec, "features.unknown.width")
        self.assertEqual(spec["warnings"], [])

        # Mismatched span vs endpoints produces endpoint_span_mismatch warning without altering values.
        mismatch_data = deepcopy(data)
        mismatch_data["observations"][-2]["value"] = 60  # 150 normalized vs 100 endpoint span
        mismatch_spec = build_spec(mismatch_data)
        self.assertEqual(mismatch_spec["measurements"]["features.leg.width"]["value"], 150)
        self.assertIn(
            {
                "code": "endpoint_span_mismatch",
                "target": "features.leg.width",
                "endpoints": ["landmarks.front_leg_rear.x", "landmarks.front_leg_front.x"],
            },
            mismatch_spec["warnings"],
        )

        # Unverified endpoint (null/unresolved value) produces endpoint_span_unverified warning.
        unverified_data = deepcopy(data)
        for obs in unverified_data["observations"]:
            if obs["id"] == "leg_rear":
                obs.update(value=None, unit="normalized", status="unresolved", confidence=0)
        unverified_spec = build_spec(unverified_data)
        self.assertIn(
            {
                "code": "endpoint_span_unverified",
                "target": "features.leg.width",
                "endpoints": ["landmarks.front_leg_rear.x", "landmarks.front_leg_front.x"],
            },
            unverified_spec["warnings"],
        )

        # Invalid semantics are rejected.
        bad_mutations = [
            lambda d: d["target_semantics"]["landmarks.top_underside.z"].update(axis="X"),
            lambda d: d["target_semantics"]["landmarks.top_underside.z"].update(kind="span"),
            lambda d: d["target_semantics"]["features.leg.width"].update(aliases=["overall.length"]),
            lambda d: d["target_semantics"]["landmarks.top_underside.z"].update(aliases=["features.front_leg.length"]),
            lambda d: d["target_semantics"]["features.leg.width"].update(endpoints=["landmarks.front_leg_rear.x"]),
            lambda d: d["target_semantics"]["features.leg.width"].update(endpoints=["overall.length", "landmarks.front.x"]),
            lambda d: d["target_semantics"].update({"features.missing.width": {
                "kind": "span", "axis": "X", "description": "not in measurements"}}),
        ]
        for index, mutate in enumerate(bad_mutations):
            with self.subTest(bad_semantics=index):
                candidate = deepcopy(data)
                mutate(candidate)
                with self.assertRaises(ValueError):
                    build_spec(candidate)

    def test_ambiguous_unsupported_and_hidden_topology_alternatives(self):
        data = fixture()
        data["observations"] += [
            observation("wheel_w_inferred", "features.wheel.width", 80, view="plan",
                        status="inferred", confidence=0.55),
            observation("interior_ambiguous", "features.axle.width", None, view="plan",
                        unit="normalized", status="ambiguous", confidence=0.2),
            observation("cavity_unsupported", "features.cavity.depth", None, view=None,
                        unit="normalized", status="unsupported", confidence=0.0),
        ]
        data["target_semantics"] = {
            "features.wheel.width": {
                "kind": "span", "axis": "Y",
                "description": "Transverse wheel thickness",
                "aliases": ["features.wheel.thickness"],
            }
        }
        data["hidden_topology"] = [
            {
                "id": "car_underbody_wheels",
                "feature": "underbody_wheels",
                "status": "inferred",
                "targets": ["features.wheel.thickness", "features.axle.width"],
                "selected_option": "four_split_outer_wheels",
                "rationale": "Provisional split outer wheels; lower centre silhouette ambiguous",
                "options": [
                    {"id": "four_split_outer_wheels", "status": "inferred", "confidence": 0.55,
                     "description": "Four separate outer wheels",
                     "evidence": ["outer wheel tracks at |y|=250"]},
                    {"id": "full_width_axle_blocks", "status": "ambiguous", "confidence": 0.45,
                     "description": "Full-width axle blocks across y=-250..250",
                     "evidence": ["front/rear silhouette could be continuous block across y=-250..250"]},
                ],
            }
        ]
        spec = build_spec(data)
        self.assertEqual(spec["measurements"]["features.wheel.width"]["status"], "inferred")
        self.assertEqual(spec["measurements"]["features.wheel.width"]["value"], 100.0)
        self.assertIsNone(spec["measurements"]["features.axle.width"]["value"])
        self.assertEqual(spec["measurements"]["features.axle.width"]["status"], "ambiguous")
        self.assertIsNone(spec["measurements"]["features.cavity.depth"]["value"])
        self.assertEqual(spec["measurements"]["features.cavity.depth"]["status"], "unsupported")
        self.assertEqual(spec["hidden_topology"][0]["targets"],
                         ["features.wheel.thickness", "features.axle.width"])
        self.assertIn(
            {
                "code": "hidden_topology_uncertainty",
                "id": "car_underbody_wheels",
                "selected_option": "four_split_outer_wheels",
                "status": "inferred",
            },
            spec["warnings"],
        )

        # Invalid hidden_topology or non-null ambiguous/unsupported observations fail validation.
        bad_cases = [
            lambda d: d["observations"].append(
                observation("bad_amb", "features.bad.width", 10, unit="normalized", status="ambiguous")
            ),
            lambda d: d["observations"].append(
                observation("bad_unsup", "features.bad.width", 10, unit="normalized", status="unsupported")
            ),
            lambda d: d["hidden_topology"][0].update(selected_option="nonexistent"),
            lambda d: d["hidden_topology"][0].update(rationale=None),
            lambda d: d["hidden_topology"][0].update(selected_option=None, status="ambiguous",
                                                     rationale="should be null when unselected"),
            lambda d: d["hidden_topology"][0].update(selected_option=None, rationale=None, status="inferred"),
            lambda d: d["hidden_topology"][0]["options"][0].update(status="ambiguous"),
            lambda d: d["hidden_topology"][0].update(targets=["features.nonexistent.width"]),
        ]
        for index, mutate in enumerate(bad_cases):
            with self.subTest(bad_hidden_topology=index):
                candidate = deepcopy(data)
                mutate(candidate)
                with self.assertRaises(ValueError):
                    build_spec(candidate)

    def test_summarize_reference_verification_reports_coverage_and_aliases(self):
        data = fixture()
        data["observations"] += [
            observation("door_w", "features.door.width", 80),
            observation("unmapped_h", "features.window.height", 40),
            observation("unresolved_z", "landmarks.ridge.z", None, unit="normalized",
                        status="ambiguous", confidence=0.1),
        ]
        data["target_semantics"] = {
            "features.door.width": {
                "kind": "span", "axis": "X",
                "description": "Door opening span along X",
                "aliases": ["features.door.length"],
            }
        }
        spec = build_spec(data)
        fake_results = {
            "overall.length": {"status": "PASS", "expected": 1000.0, "actual": 1000.0, "reason": "within tolerance"},
            "overall.width": {"status": "PASS", "expected": 250.0, "actual": 250.0, "reason": "within tolerance"},
            "overall.height": {"status": "PASS", "expected": 200.0, "actual": 200.0, "reason": "within tolerance"},
            "landmarks.front.x": {"status": "PASS", "expected": 1000.0, "actual": 1000.0, "reason": "within tolerance"},
            "features.door.width": {"status": "FAIL", "expected": 200.0, "actual": 180.0, "reason": "outside tolerance"},
            "features.window.height": {"status": "UNKNOWN", "expected": 100.0, "actual": None,
                                       "reason": "no supported scene measurement or landmark mapping"},
            "landmarks.ridge.z": {"status": "UNKNOWN", "expected": None, "actual": None,
                                  "reason": "reference unresolved, conflicting, provisional or affected by an issue"},
        }
        summary = summarize_reference_verification(spec, fake_results, include_aliases=True)
        self.assertEqual(summary["coverage"]["passed_targets"],
                         ["landmarks.front.x", "overall.height", "overall.length", "overall.width"])
        self.assertEqual(summary["coverage"]["failed_targets"], ["features.door.width"])
        self.assertEqual(summary["coverage"]["unknown_targets"],
                         ["features.window.height", "landmarks.ridge.z"])
        self.assertEqual(summary["coverage"]["measured_non_scale_count"], 4)
        self.assertEqual(summary["coverage"]["non_scale_targets"], 6)
        self.assertEqual(summary["coverage"]["unmapped_targets"], ["features.window.height"])
        self.assertEqual(summary["measurements_normalized"]["features.door.length"], 180.0)
        self.assertIsNone(summary["measurements_normalized"]["features.window.height"])
        self.assertIsNone(fake_results["features.window.height"]["actual"])

    def test_s2_skill_document_exists_and_covers_workflow(self):
        skill_path = Path(__file__).resolve().parents[1] / "skills/blender-orthographic-reconstruction/SKILL.md"
        self.assertTrue(skill_path.is_file())
        text = skill_path.read_text(encoding="utf-8")
        lines = text.splitlines()
        self.assertLessEqual(len(lines), 220)
        self.assertTrue(text.startswith("---\nname: blender-orthographic-reconstruction\n"))
        for required in (
            "Reference Measurement",
            "S7",
            "target_semantics",
            "hidden_topology",
            "summarize_reference_verification",
            "mesh_audit",
            "spatial_map",
            "lines_scan",
            "capture_scene_views",
            "full_width_axle_blocks",
            "four_split_outer_wheels",
        ):
            self.assertIn(required, text)

    def test_compare_reference_sections_and_summary_integration(self):
        from aiball3d.reference_assertions import compare_reference_sections
        from tests.test_lines_scan import synthetic_section_loft

        verts, faces, _xs, _widths = synthetic_section_loft()
        data = fixture()
        data["owner_length_m"] = {"value": 5.0, "evidence": ["5 m synthetic loft"]}
        data["views"][0]["length_source"] = 500
        data["views"][1]["length_source"] = 500
        data["observations"] = [
            observation("len", "overall.length", 500, view="plan"),
            observation("wid", "overall.width", 225.0, view="plan"),
            observation("hei", "overall.height", 100.0, view="profile"),
            observation("s0_x", "landmarks.s0.x", 0.0, view="profile"),
            observation("s1_x", "landmarks.s1.x", 250.0, view="profile"),
            observation("s0_w", "features.s0.width", 100.0, view="plan"),
            observation("s1_w", "features.s1.width", 225.0, view="plan"),
            observation("x1_x", "landmarks.x1.x", 100.0, view="profile"),
            observation("x1_w", "features.x1.width", 150.0, view="plan"),
        ]
        spec = build_spec(data)
        sec_report = compare_reference_sections(
            spec,
            {"vertices": verts, "faces": faces},
            [
                {"station_target": "landmarks.x1.x", "target": "features.x1.width"},
                {"position": 2.0, "interpolate": {
                    "from_target": "features.s0.width",
                    "to_target": "features.s1.width",
                    "from_station_target": "landmarks.s0.x",
                    "to_station_target": "landmarks.s1.x",
                }},
            ],
            axis="X",
            width_axis="Y",
            space="WORLD",
        )
        self.assertEqual(sec_report["summary"]["passed_sections"], 2, sec_report)
        self.assertEqual(sec_report["summary"]["unknown_sections"], 0)
        rows = sec_report["sections"]
        self.assertEqual(rows[0]["status"], "PASS")
        self.assertEqual(rows[1]["status"], "PASS")
        self.assertAlmostEqual(rows[0]["abs_deviation_width_bu"], 0.0, places=6)
        self.assertAlmostEqual(rows[0]["pct_deviation"], 0.0, places=6)
        self.assertEqual(rows[0]["provenance"]["source_view"], "plan")
        self.assertEqual(rows[0]["provenance"]["view_length_source"], 500)

        fake_results = {
            t: {"status": "PASS", "expected": rec["value"], "actual": rec["value"], "reason": "within tolerance"}
            for t, rec in spec["measurements"].items()
        }
        summary = summarize_reference_verification(spec, fake_results, section_comparisons=sec_report)
        self.assertEqual(summary["section_comparisons"]["summary"]["total_sections"], 2)
        self.assertEqual(summary["section_comparisons"]["summary"]["passed_sections"], 2)
        self.assertEqual(summary["section_comparisons"]["summary"]["unknown_sections"], 0)
        self.assertFalse(summary["section_comparisons"]["summary"]["whole_shape_certified"])
        self.assertFalse(summary["uncertainty"]["whole_shape_certified"])


if __name__ == "__main__":
    unittest.main()



