# SPDX-License-Identifier: GPL-3.0-or-later
"""Agent-authored observations -> deterministic, image-independent geometry spec.

Standard library only. Contract and interpretation workflow:
skills/reference-measurement/SKILL.md. No pixel extraction or Blender access.
"""
import argparse
from copy import deepcopy
import json
import math
from pathlib import Path
import re


COORDINATES = {
    "origin": "stern_or_rear_at_baseline", "x": "toward_bow_or_front",
    "y": "toward_starboard_or_right", "z": "up", "handedness": "left",
    "profile_and_plan_front": "right",
}
_TARGET = re.compile(r"(?:overall\.(?:length|width|height)|(?:landmarks|features)\.[a-zA-Z0-9_]+\.[a-zA-Z0-9_]+)\Z")


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _number(value, label, *, minimum=None, positive=False):
    _require(type(value) in (int, float), label + " must be a finite number")
    try:
        value = float(value)
    except OverflowError:
        raise ValueError(label + " is outside finite numeric range") from None
    _require(math.isfinite(value), label + " must be finite")
    _require(not positive or value > 0, label + " must be positive")
    _require(minimum is None or value >= minimum, label + " is below minimum")
    return 0.0 if value == 0 else value


def _text(value, label):
    _require(isinstance(value, str) and bool(value.strip()), label + " must be nonempty text")
    return value


def _fields(value, required, optional=()):
    _require(isinstance(value, dict), "expected an object")
    _require(set(required) <= value.keys(), "missing fields: " + ", ".join(sorted(set(required) - value.keys())))
    _require(not value.keys() - set(required) - set(optional), "unknown fields in object")


def _evidence(value):
    _require(isinstance(value, list) and bool(value), "nonempty evidence list required")
    for item in value:
        _text(item, "evidence")


def _finite_tree(value):
    # Check even metadata; NaN/Infinity are never valid interchange JSON.
    if type(value) in (int, float):
        _number(value, "numeric value")
    elif isinstance(value, dict):
        _require(all(isinstance(k, str) for k in value), "JSON keys must be strings")
        for item in value.values():
            _finite_tree(item)
    elif isinstance(value, list):
        for item in value:
            _finite_tree(item)
    else:
        _require(value is None or type(value) in (str, bool), "non-JSON value")


def _disagree(a, b, absolute, relative):
    # relative < 1 keeps the threshold finite. An overflowing opposite-sign
    # difference is necessarily larger than that threshold; no infinity is emitted.
    return abs(a - b) > max(absolute, relative * max(abs(a), abs(b)))


def _intrinsic_semantics(target):
    if target.startswith("overall."):
        return "span", {"overall.length": "X", "overall.width": "Y", "overall.height": "Z"}[target]
    if target.startswith("landmarks."):
        suffix = target.rsplit(".", 1)[-1]
        _require(suffix in ("x", "y", "z"), "landmark target must end with .x, .y or .z")
        return "coordinate", suffix.upper()
    return "span", None


def resolve_target(spec, target):
    """Resolve a canonical target or declared target_semantics alias in a v1 spec."""
    _require(isinstance(spec, dict) and isinstance(spec.get("measurements"), dict), "valid spec required")
    _require(isinstance(target, str) and bool(_TARGET.fullmatch(target)), "invalid measurement target")
    if target in spec["measurements"]:
        return target
    semantics = spec.get("target_semantics", {})
    if isinstance(semantics, dict):
        for canonical, entry in semantics.items():
            if isinstance(entry, dict) and target in entry.get("aliases", ()):
                return canonical
    raise ValueError("unknown measurement target: " + target)


def build_spec(document):
    """Validate observations; return a new spec dict. Never average or mutate input."""
    _finite_tree(document)
    data = deepcopy(document)
    _fields(data, ("schema", "version", "object_class", "reference", "views",
                   "owner_length_m", "tolerance", "observations"),
            ("choices", "issues", "plausibility_profiles", "target_semantics", "hidden_topology"))
    _require(data["schema"] == "aiball3d.reference_observations" and
             type(data["version"]) is int and data["version"] == 1, "unsupported observation schema/version")
    _text(data["object_class"], "object_class")
    _fields(data["reference"], ("id", "layout"))
    for value in data["reference"].values():
        _text(value, "reference")
    _fields(data["tolerance"], ("absolute_normalized", "relative"))
    absolute = _number(data["tolerance"]["absolute_normalized"], "absolute tolerance", minimum=0)
    relative = _number(data["tolerance"]["relative"], "relative tolerance", minimum=0)
    _require(relative < 1, "relative tolerance must be below 1")
    scale = data["owner_length_m"]
    metres_per_unit = None
    if scale is not None:
        _fields(scale, ("value", "evidence"))
        length = _number(scale["value"], "owner length", positive=True)
        _evidence(scale["evidence"])
        metres_per_unit = _number(length / 1000, "physical conversion", positive=True)

    views = {}
    _require(isinstance(data["views"], list) and bool(data["views"]), "views must be a nonempty list")
    warnings = []
    for view in data["views"]:
        _fields(view, ("id", "kind", "projection", "location", "orientation",
                       "length_source", "evidence"))
        for key in ("id", "kind", "location", "orientation"):
            _text(view[key], "view " + key)
        _require(view["projection"] in ("orthographic", "perspective", "unknown"), "invalid projection")
        _require(view["id"] not in views, "duplicate view id")
        _evidence(view["evidence"])
        if view["length_source"] is not None:
            view["length_source"] = _number(view["length_source"], "source length", positive=True)
            _require(view["projection"] == "orthographic", "source calibration requires orthographic view")
        else:
            warnings.append({"code": "no_length_calibration", "view": view["id"]})
        views[view["id"]] = view

    raw_semantics = data.get("target_semantics")
    target_semantics, alias_map = {}, {}
    if raw_semantics is not None:
        _require(isinstance(raw_semantics, dict), "target_semantics must be an object")
        for target, sem in sorted(raw_semantics.items()):
            _require(isinstance(target, str) and bool(_TARGET.fullmatch(target)), "invalid semantic target")
            _fields(sem, ("kind", "axis", "description"), ("aliases", "endpoints"))
            kind, axis = sem["kind"], sem["axis"]
            _require(kind in ("span", "coordinate"), "invalid target semantic kind")
            _require(axis in ("X", "Y", "Z"), "invalid target semantic axis")
            description = _text(sem["description"], "target description")
            expected_kind, expected_axis = _intrinsic_semantics(target)
            _require(kind == expected_kind and (expected_axis is None or axis == expected_axis),
                     "target semantics mismatch")
            entry = {"kind": kind, "axis": axis, "description": description}
            if "aliases" in sem:
                aliases = sem["aliases"]
                _require(isinstance(aliases, list) and bool(aliases), "aliases must be a nonempty list")
                seen_aliases = set()
                for alias in aliases:
                    _require(isinstance(alias, str) and bool(_TARGET.fullmatch(alias)), "invalid target alias")
                    _require(alias != target and alias not in raw_semantics and alias not in alias_map
                             and alias not in seen_aliases and not alias.startswith("overall."),
                             "duplicate or conflicting target alias")
                    if alias.startswith("landmarks."):
                        _, alias_axis = _intrinsic_semantics(alias)
                        _require(axis == alias_axis, "landmark alias axis mismatch")
                    seen_aliases.add(alias)
                    alias_map[alias] = target
                entry["aliases"] = list(aliases)
            if "endpoints" in sem:
                _require(kind == "span", "endpoints require a span target")
                endpoints = sem["endpoints"]
                _require(isinstance(endpoints, list) and len(endpoints) == 2 and
                         all(isinstance(e, str) and bool(_TARGET.fullmatch(e)) for e in endpoints) and
                         endpoints[0] != endpoints[1], "endpoints must be two distinct landmark targets")
                entry["endpoints"] = list(endpoints)
            target_semantics[target] = entry

    observations, groups = {}, {"overall." + key: [] for key in ("length", "width", "height")}
    _require(isinstance(data["observations"], list), "observations must be a list")
    for obs in data["observations"]:
        _fields(obs, ("id", "target", "value", "unit", "view", "status", "confidence", "evidence"))
        _text(obs["id"], "observation id")
        _require(obs["id"] not in observations, "duplicate observation id")
        _require(isinstance(obs["target"], str) and bool(_TARGET.fullmatch(obs["target"])), "invalid measurement target")
        canonical_target = alias_map.get(obs["target"], obs["target"])
        _require(obs["unit"] in ("source", "normalized", "m"), "invalid observation unit")
        _require(obs["view"] is None or isinstance(obs["view"], str) and obs["view"] in views, "unknown observation view")
        _require(obs["status"] in ("observed", "inferred", "unresolved", "ambiguous", "unsupported"),
                 "invalid observation status")
        _require((obs["value"] is None) == (obs["status"] in ("unresolved", "ambiguous", "unsupported")),
                 "null values must be unresolved")
        confidence = _number(obs["confidence"], "confidence", minimum=0)
        _require(confidence <= 1, "confidence must be in [0, 1]")
        _evidence(obs["evidence"])
        if obs["unit"] == "source":
            _require(obs["view"] is not None, "source observations require a view")
        value = obs["value"]
        normalized = None
        if value is not None:
            value = _number(value, "observation value")
            if canonical_target.startswith("overall."):
                _require(value > 0, "overall dimensions must be positive")
            elif canonical_target in target_semantics and target_semantics[canonical_target]["kind"] == "span":
                _require(value > 0, "span dimensions must be positive")
            if obs["unit"] == "normalized":
                normalized = value
            elif obs["unit"] == "m":
                if metres_per_unit is not None:
                    normalized = value / metres_per_unit
            else:
                calibration = views[obs["view"]]["length_source"]
                if calibration is not None:
                    normalized = value / calibration * 1000
            if normalized is not None:
                normalized = _number(normalized, "normalized result")
                _require(value == 0 or normalized != 0, "normalization underflow")
            else:
                warnings.append({"code": "unscaled_observation", "observation": obs["id"]})
        obs["normalized_value"] = normalized
        observations[obs["id"]] = obs
        groups.setdefault(canonical_target, []).append(obs)

    _require(set(target_semantics) <= groups.keys(), "target_semantics must name known targets")
    for target, sem in target_semantics.items():
        if "endpoints" in sem:
            start_t, end_t = (alias_map.get(e, e) for e in sem["endpoints"])
            _require(start_t != end_t and all(
                t in groups and t.startswith("landmarks.") and t.rsplit(".", 1)[-1].upper() == sem["axis"]
                for t in (start_t, end_t)
            ), "endpoints must be known landmarks on the span axis")

    choices = data.get("choices", {})
    _require(isinstance(choices, dict) and not choices.keys() - groups.keys(), "choices must name known targets")
    measurements, conflicts = {}, []
    for target, items in sorted(groups.items()):
        items.sort(key=lambda obs: obs["id"])
        usable = [obs for obs in items if obs["normalized_value"] is not None]
        pairs = [[a["id"], b["id"]] for i, a in enumerate(usable) for b in usable[i + 1:]
                 if _disagree(a["normalized_value"], b["normalized_value"], absolute, relative)]
        if target == "overall.length":
            _require(not usable or any(not _disagree(o["normalized_value"], 1000, absolute, relative) for o in usable),
                     "overall.length has no evidence agreeing with the 1000-unit calibration")
        if pairs:
            conflicts.append({"target": target, "pairs": pairs,
                              "observations": [obs["id"] for obs in items]})
        selected, rationale = None, None
        if target in choices:
            choice = choices[target]
            _fields(choice, ("observation", "rationale"))
            rationale = _text(choice["rationale"], "choice rationale")
            selected = next((obs for obs in usable if obs["id"] == choice["observation"]), None)
            _require(selected is not None, "choice must select a usable observation of its target")
            if target == "overall.length":
                _require(not _disagree(selected["normalized_value"], 1000, absolute, relative),
                         "adopted overall length must agree with the 1000-unit calibration")
        elif usable and not pairs:
            selected = min(usable, key=lambda obs: (-obs["confidence"], obs["id"]))
            rationale = "Highest confidence agreeing observation; id breaks ties. No averaging."
        statuses = {obs["status"] for obs in items}
        unresolved_status = (next(iter(statuses)) if len(statuses) == 1 and
                             next(iter(statuses)) in ("ambiguous", "unsupported") else "unresolved")
        measurements[target] = {
            "value": selected["normalized_value"] if selected else None,
            "unit": "normalized", "status": selected["status"] if selected else unresolved_status,
            "confidence": selected["confidence"] if selected else None,
            "selected_observation": selected["id"] if selected else None,
            "provisional": bool(selected and pairs), "rationale": rationale,
            "observations": [obs["id"] for obs in items],
        }
        if selected is None:
            warnings.append({"code": "unresolved_measurement", "target": target})

    for target, sem in sorted(target_semantics.items()):
        if "endpoints" in sem:
            start_t, end_t = (alias_map.get(e, e) for e in sem["endpoints"])
            span_val = measurements[target]["value"]
            start_val, end_val = measurements[start_t]["value"], measurements[end_t]["value"]
            if span_val is not None and start_val is not None and end_val is not None:
                expected_span = end_val - start_val
                if expected_span <= 0 or _disagree(expected_span, span_val, absolute, relative):
                    warnings.append({"code": "endpoint_span_mismatch", "target": target,
                                     "endpoints": [start_t, end_t]})
            elif span_val is not None and (start_val is None or end_val is None):
                warnings.append({"code": "endpoint_span_unverified", "target": target,
                                 "endpoints": [start_t, end_t]})

    issues = data.get("issues", [])
    _require(isinstance(issues, list), "issues must be a list")
    issue_ids = set()
    for issue in issues:
        _fields(issue, ("id", "targets", "observations", "evidence"))
        _text(issue["id"], "issue id")
        _require(issue["id"] not in issue_ids, "duplicate issue id")
        issue_ids.add(issue["id"])
        _evidence(issue["evidence"])
        _require(isinstance(issue["targets"], list) and bool(issue["targets"]) and
                 all(isinstance(item, str) and alias_map.get(item, item) in groups for item in issue["targets"]),
                 "invalid issue references")
        _require(isinstance(issue["observations"], list) and bool(issue["observations"]) and
                 all(isinstance(item, str) and item in observations for item in issue["observations"]),
                 "invalid issue references")

    raw_topology = data.get("hidden_topology")
    hidden_topology = []
    if raw_topology is not None:
        _require(isinstance(raw_topology, list), "hidden_topology must be a list")
        topo_ids = set()
        for item in raw_topology:
            _fields(item, ("id", "feature", "status", "targets", "options", "selected_option", "rationale"))
            _text(item["id"], "hidden topology id")
            _require(item["id"] not in topo_ids, "duplicate hidden topology id")
            topo_ids.add(item["id"])
            _text(item["feature"], "hidden topology feature")
            _require(item["status"] in ("observed", "inferred", "ambiguous", "unsupported"),
                     "invalid hidden topology status")
            _require(isinstance(item["targets"], list) and bool(item["targets"]) and
                     all(isinstance(t, str) and alias_map.get(t, t) in groups for t in item["targets"]),
                     "invalid hidden topology targets")
            _require(isinstance(item["options"], list) and len(item["options"]) >= 2,
                     "hidden topology requires at least two options")
            opt_by_id = {}
            for opt in item["options"]:
                _fields(opt, ("id", "status", "confidence", "description", "evidence"))
                _text(opt["id"], "option id")
                _require(opt["id"] not in opt_by_id, "duplicate hidden topology option id")
                _require(opt["status"] in ("observed", "inferred", "ambiguous", "unsupported"),
                         "invalid option status")
                opt_conf = _number(opt["confidence"], "option confidence", minimum=0)
                _require(opt_conf <= 1, "option confidence must be in [0, 1]")
                opt["confidence"] = opt_conf
                _text(opt["description"], "option description")
                _evidence(opt["evidence"])
                opt_by_id[opt["id"]] = opt
            selected_opt = item["selected_option"]
            if selected_opt is None:
                _require(item["rationale"] is None, "rationale must be null when no option is selected")
                _require(item["status"] in ("ambiguous", "unsupported"),
                         "unselected hidden topology must be ambiguous or unsupported")
            else:
                _text(selected_opt, "selected_option")
                _require(selected_opt in opt_by_id, "selected_option must name a listed option")
                _require(opt_by_id[selected_opt]["status"] in ("observed", "inferred"),
                         "selected_option must be observed or inferred")
                _text(item["rationale"], "hidden topology rationale")
            if item["status"] != "observed" or selected_opt is None:
                warnings.append({"code": "hidden_topology_uncertainty", "id": item["id"],
                                 "selected_option": selected_opt, "status": item["status"]})
            hidden_topology.append(item)

    profiles = data.get("plausibility_profiles", {})
    _require(isinstance(profiles, dict), "profiles must be an object")
    for object_class, rules in sorted(profiles.items()):
        _text(object_class, "profile class")
        _require(isinstance(rules, list), "profile must contain a rule list")
        rule_ids = set()
        for rule in rules:
            _fields(rule, ("id", "numerator", "denominator", "min", "max"))
            _text(rule["id"], "rule id")
            _require(rule["id"] not in rule_ids, "duplicate plausibility rule")
            rule_ids.add(rule["id"])
            for key in ("numerator", "denominator"):
                _require(isinstance(rule[key], str) and alias_map.get(rule[key], rule[key]) in groups,
                         "unknown plausibility target")
            lower = _number(rule["min"], "ratio min", minimum=0)
            upper = _number(rule["max"], "ratio max", minimum=0)
            _require(lower <= upper, "reversed ratio bounds")
            if object_class != data["object_class"]:
                continue
            a, b = (measurements[alias_map.get(rule[key], rule[key])]["value"] for key in ("numerator", "denominator"))
            ratio = None if a is None or b in (None, 0) else a / b
            if ratio is None or not math.isfinite(ratio):
                warnings.append({"code": "plausibility_unassessed", "rule": rule["id"]})
            elif not lower <= ratio <= upper:
                warnings.append({"code": "plausibility_outside_bounds", "rule": rule["id"],
                                 "ratio": ratio, "min": lower, "max": upper})

    result = {
        "schema": "aiball3d.reference_spec", "version": 1,
        "object_class": data["object_class"], "reference": data["reference"],
        "coordinates": dict(COORDINATES),
        "normalization": {"overall_length": 1000, "unit": "normalized",
                          "length_evidence_available": any(o["normalized_value"] is not None
                                                           for o in groups["overall.length"])},
        "physical_scale": {"owner_length_m": scale, "metres_per_normalized_unit": metres_per_unit},
        "confidence_definition": "Agent judgement of evidence strength, 0..1; not a calibrated probability.",
        "tolerance": data["tolerance"], "views": sorted(views.values(), key=lambda v: v["id"]),
        "measurements": measurements, "observations": sorted(observations.values(), key=lambda o: o["id"]),
        "conflicts": conflicts, "issues": sorted(issues, key=lambda i: i["id"]),
        "plausibility_profiles": profiles,
        "warnings": sorted(warnings, key=lambda w: json.dumps(w, sort_keys=True)),
    }
    if raw_semantics is not None:
        result["target_semantics"] = dict(sorted(target_semantics.items()))
    if raw_topology is not None:
        result["hidden_topology"] = sorted(hidden_topology, key=lambda h: h["id"])
    return result


def spec_json(document):
    """Canonical UTF-8 JSON, sorted object keys, no timestamps or NaN."""
    return json.dumps(build_spec(document), sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False) + "\n"


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        _require(key not in result, "duplicate JSON key: " + key)
        result[key] = value
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("observations", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args(argv)
    try:
        _require(args.observations.resolve() != args.output.resolve(), "output must differ from observations")
        data = json.loads(args.observations.read_text(encoding="utf-8"), object_pairs_hook=_unique_object)
        result = spec_json(data)
        args.output.write_text(result, encoding="utf-8")
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        parser.exit(2, "reference measurement: " + str(exc) + "\n")


if __name__ == "__main__":
    main()
