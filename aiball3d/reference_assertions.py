# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare a reference spec with base or evaluated mesh geometry in Blender.

Call on Blender's main thread. See skills/reference-measurement/SKILL.md for
coordinate, tolerance and measurement limitations.
"""
import json
import math
import time

from . import lines_core as _lines_core
from .reference_measurement import build_spec, _finite_tree, _number, _fields


def _validated_spec(spec):
    """Rebuild the generated spec from its retained inputs; reject tampering."""
    try:
        _finite_tree(spec)
        _fields(spec, ("schema", "version", "object_class", "reference", "coordinates",
                       "normalization", "physical_scale", "confidence_definition", "tolerance",
                       "views", "measurements", "observations", "conflicts", "issues",
                       "plausibility_profiles", "warnings"),
                ("target_semantics", "hidden_topology"))
        if spec["schema"] != "aiball3d.reference_spec" or type(spec["version"]) is not int or spec["version"] != 1:
            raise ValueError("unsupported spec schema/version")
        _fields(spec["physical_scale"], ("owner_length_m", "metres_per_normalized_unit"))
        observations = []
        for obs in spec["observations"]:
            _fields(obs, ("id", "target", "value", "unit", "view", "status", "confidence", "evidence", "normalized_value"))
            observations.append({k: v for k, v in obs.items() if k != "normalized_value"})
        choices = {}
        for target, record in spec["measurements"].items():
            if record["selected_observation"] is not None:
                choices[target] = {"observation": record["selected_observation"], "rationale": record["rationale"]}
        source = dict(schema="aiball3d.reference_observations", version=1,
                      object_class=spec["object_class"], reference=spec["reference"],
                      views=spec["views"], owner_length_m=spec["physical_scale"]["owner_length_m"],
                      tolerance=spec["tolerance"], observations=observations, choices=choices,
                      issues=spec["issues"], plausibility_profiles=spec["plausibility_profiles"])
        if "target_semantics" in spec:
            source["target_semantics"] = spec["target_semantics"]
        if "hidden_topology" in spec:
            source["hidden_topology"] = spec["hidden_topology"]
        if json.dumps(build_spec(source), sort_keys=True) != json.dumps(spec, sort_keys=True):
            raise ValueError("spec is inconsistent with retained observations")
    except (KeyError, TypeError, AttributeError, OverflowError, RecursionError) as exc:
        raise ValueError("malformed reference spec") from exc


def _alias_map(spec):
    semantics = spec.get("target_semantics", {})
    return {
        alias: canonical
        for canonical, sem in semantics.items()
        for alias in sem.get("aliases", ())
    }


def assert_reference(spec, objects, *, origin_world_bu, tolerance, landmarks=None,
                     features=None, normalized_units_per_bu=None, expected_object_names=None,
                     min_confidence=0.5, allow_inferred=True):
    """Return per-target results for explicit scene mesh objects and mappings.

    tolerance has absolute_normalized and relative fields. landmarks maps a full
    landmark target (or declared alias) to (object, base-mesh vertex index) or
    {"object"|"objects": ..., "bound": "min"|"max"}. features maps a feature
    target (or declared alias) to {"object"|"objects": ..., "axis": "X"|"Y"|"Z"},
    {"vertices": ..., "axis": "X"|"Y"|"Z"}, or {"kind": "section", "object": ...,
    "axis": "X"|"Y"|"Z", "station_axis": "X"|"Y"|"Z", "station_bu"|"station_m"|
    "station_normalized"|"station_target": ...}. World axes map canonical (X,Y,Z)
    to (+X,-Y,+Z); origin_world_bu is the canonical origin in world BU. By
    default scene unit scale converts BU to metres and owner length sets the
    reference scale. An explicit normalized_units_per_bu instead checks only
    normalized geometry, never physical size; it requires a declared object-name
    scope matching objects for a verdict. Base meshes exclude modifiers and
    deformations. Updating the view layer can run Blender handlers.
    """
    import bpy
    from .lines_scan import lines_scan_reference
    _validated_spec(spec)
    _fields(tolerance, ("absolute_normalized", "relative"))
    absolute = _number(tolerance["absolute_normalized"], "absolute tolerance", minimum=0)
    relative = _number(tolerance["relative"], "relative tolerance", minimum=0)
    if relative >= 1:
        raise ValueError("relative tolerance must be below 1")
    if not isinstance(allow_inferred, bool):
        raise ValueError("allow_inferred must be a boolean")
    min_conf = _number(min_confidence, "min_confidence", minimum=0)
    if min_conf > 1:
        raise ValueError("min_confidence must be at most 1")
    if not isinstance(origin_world_bu, (list, tuple)) or len(origin_world_bu) != 3:
        raise ValueError("origin_world_bu must contain three numbers")
    origin = tuple(_number(v, "origin") for v in origin_world_bu)
    normalized_scale = (None if normalized_units_per_bu is None else
                        _number(normalized_units_per_bu, "normalized_units_per_bu", positive=True))
    if expected_object_names is not None:
        if (not isinstance(expected_object_names, (list, tuple)) or not expected_object_names or
                any(not isinstance(name, str) or not name for name in expected_object_names) or
                len(set(expected_object_names)) != len(expected_object_names)):
            raise ValueError("expected_object_names must be a nonempty list of unique names")
    if not isinstance(objects, (list, tuple)) or not objects:
        raise ValueError("objects must be a nonempty list or tuple")
    scene = bpy.context.scene
    layer = bpy.context.view_layer
    pointers = set()
    for obj in objects:
        try:
            if not isinstance(obj, bpy.types.Object) or obj.type != 'MESH' or layer.objects.get(obj.name) != obj or scene.objects.get(obj.name) != obj:
                raise ValueError("objects must be mesh objects in the active scene and view layer")
            if obj.mode != "OBJECT":
                raise ValueError("objects must be in Object mode; edit mesh data may be stale")
            pointer = obj.as_pointer()
        except ReferenceError:
            raise ValueError("object has been removed") from None
        if pointer in pointers:
            raise ValueError("duplicate objects")
        pointers.add(pointer)
    semantics = spec.get("target_semantics", {})
    alias_map = _alias_map(spec)
    landmarks = {} if landmarks is None else landmarks
    if not isinstance(landmarks, dict):
        raise ValueError("landmarks must be a mapping")
    resolved_landmarks = {}
    for raw_target, mapping in landmarks.items():
        if not isinstance(raw_target, str):
            raise ValueError("unsupported landmark target")
        target = alias_map.get(raw_target, raw_target)
        if target not in spec["measurements"] or not target.startswith("landmarks.") or target.rsplit('.', 1)[-1] not in ('x', 'y', 'z'):
            raise ValueError("unsupported landmark target")
        if target in resolved_landmarks:
            raise ValueError("duplicate landmark target mapping")
        if isinstance(mapping, (tuple, list)):
            if len(mapping) != 2 or not any(mapping[0] == obj for obj in objects) or type(mapping[1]) is not int or mapping[1] < 0:
                raise ValueError("landmark must identify an included object and vertex index")
            resolved_landmarks[target] = ("vertex", mapping[0], mapping[1], raw_target)
        elif isinstance(mapping, dict):
            _fields(mapping, ("bound",), ("object", "objects", "axis"))
            if ("object" in mapping) == ("objects" in mapping):
                raise ValueError("landmark bound mapping requires exactly one of object or objects")
            bound = mapping["bound"]
            if bound not in ("min", "max"):
                raise ValueError("landmark bound must be min or max")
            expected_axis = target.rsplit('.', 1)[-1].upper()
            if "axis" in mapping and mapping["axis"] != expected_axis:
                raise ValueError("landmark mapping axis mismatch")
            mapped_objs = ([mapping["object"]] if "object" in mapping else
                           list(mapping["objects"]) if isinstance(mapping["objects"], (list, tuple)) else [])
            if (not mapped_objs or any(not any(m == obj for obj in objects) for m in mapped_objs) or
                    len({m.as_pointer() for m in mapped_objs}) != len(mapped_objs)):
                raise ValueError("landmark bound must identify distinct included objects")
            resolved_landmarks[target] = ("bound", mapped_objs, bound, raw_target)
        else:
            raise ValueError("landmark must identify an included object and vertex index")

    features = {} if features is None else features
    if not isinstance(features, dict):
        raise ValueError("features must be a mapping")
    resolved_features = {}
    for raw_target, mapping in features.items():
        if not isinstance(raw_target, str):
            raise ValueError("unsupported feature target")
        target = alias_map.get(raw_target, raw_target)
        if target not in spec["measurements"] or not target.startswith("features."):
            raise ValueError("unsupported feature target")
        if target in resolved_features:
            raise ValueError("duplicate feature target mapping")
        if not isinstance(mapping, dict):
            raise ValueError("feature mapping must be a mapping")
        sem_axis = semantics.get(target, {}).get("axis")
        if mapping.get("kind") == "section" and "width_axis" in mapping and "station_axis" not in mapping:
            axis_name = mapping.get("width_axis", sem_axis)
            st_axis_default = mapping.get("axis", "X" if axis_name != "X" else None)
        else:
            axis_name = mapping.get("axis", mapping.get("width_axis", sem_axis))
            st_axis_default = mapping.get("station_axis", "X" if axis_name != "X" else None)
        if axis_name not in ("X", "Y", "Z") or (sem_axis is not None and axis_name != sem_axis):
            raise ValueError("feature mapping requires a valid X, Y or Z axis matching target_semantics")
        if mapping.get("kind") == "section":
            _fields(mapping, ("kind", "object"),
                    ("axis", "width_axis", "station_axis", "position", "station_bu", "station_m",
                     "station_normalized", "station_target", "space", "evaluated", "refresh",
                     "allow_concave", "contour_mode", "contour_index", "allow_multi_component",
                     "target_metric"))
            sec_obj = mapping["object"]
            if not any(sec_obj == o for o in objects):
                raise ValueError("section feature must identify an included object")
            st_axis = st_axis_default
            if st_axis not in ("X", "Y", "Z") or st_axis == axis_name:
                raise ValueError("section feature requires a distinct station_axis in X, Y or Z")
            pos_keys = [k for k in ("position", "station_bu", "station_m", "station_normalized", "station_target") if k in mapping]
            if len(pos_keys) != 1:
                raise ValueError("section feature requires exactly one station position key")
            sec_space = mapping.get("space", "WORLD")
            sec_eval = mapping.get("evaluated", False)
            sec_refresh = mapping.get("refresh", False)
            if (sec_space not in ("LOCAL", "WORLD") or not isinstance(sec_eval, bool)
                    or not isinstance(sec_refresh, bool) or (sec_refresh and not sec_eval)):
                raise ValueError("invalid section evaluation or space option")
            resolved_features[target] = ("section", (sec_obj, st_axis, mapping), axis_name, raw_target)
        elif "vertices" in mapping:
            _fields(mapping, ("vertices",), ("object", "axis"))
            verts = mapping["vertices"]
            if not isinstance(verts, (list, tuple)) or len(verts) != 2:
                raise ValueError("feature vertex span requires two vertices")
            if "object" in mapping:
                obj = mapping["object"]
                if (not any(obj == o for o in objects) or
                        any(type(i) is not int or i < 0 for i in verts) or verts[0] == verts[1]):
                    raise ValueError("feature vertex span must identify an included object and two distinct vertex indices")
                pair = ((obj, verts[0]), (obj, verts[1]))
            else:
                if any(not isinstance(v, (list, tuple)) or len(v) != 2 or
                       not any(v[0] == o for o in objects) or type(v[1]) is not int or v[1] < 0 for v in verts):
                    raise ValueError("feature vertex span must identify included objects and vertex indices")
                if verts[0][0].as_pointer() == verts[1][0].as_pointer() and verts[0][1] == verts[1][1]:
                    raise ValueError("feature vertex span requires two distinct vertices")
                pair = ((verts[0][0], verts[0][1]), (verts[1][0], verts[1][1]))
            resolved_features[target] = ("vertex_span", pair, axis_name, raw_target)
        else:
            _fields(mapping, (), ("object", "objects", "axis"))
            if ("object" in mapping) == ("objects" in mapping):
                raise ValueError("feature span mapping requires exactly one of object or objects")
            mapped_objs = ([mapping["object"]] if "object" in mapping else
                           list(mapping["objects"]) if isinstance(mapping["objects"], (list, tuple)) else [])
            if (not mapped_objs or any(not any(m == obj for obj in objects) for m in mapped_objs) or
                    len({m.as_pointer() for m in mapped_objs}) != len(mapped_objs)):
                raise ValueError("feature span must identify distinct included objects")
            resolved_features[target] = ("object_span", mapped_objs, axis_name, raw_target)

    scale = _number(scene.unit_settings.scale_length, "scene scale_length", positive=True)
    layer.update()
    points = {}
    for obj in objects:
        try:
            coords = [tuple(float(c) for c in (obj.matrix_world @ v.co)) for v in obj.data.vertices]
            points[obj.name] = coords if all(all(math.isfinite(c) for c in p) for p in coords) else None
        except (RuntimeError, ValueError, OverflowError):
            points[obj.name] = None
    all_points = [p for coords in points.values() if coords for p in coords]
    complete = all(points[obj.name] for obj in objects)
    physical = spec["physical_scale"]["metres_per_normalized_unit"]
    scope_matches = (expected_object_names is not None and
                     set(expected_object_names) == {obj.name for obj in objects})
    conflicts = {c["target"] for c in spec["conflicts"]}
    issues = {alias_map.get(target, target) for issue in spec["issues"] for target in issue["targets"]}
    unresolved = {alias_map.get(obs["target"], obs["target"]) for obs in spec["observations"] if obs["normalized_value"] is None}
    unresolved_topology = {
        alias_map.get(t, t)
        for ht in spec.get("hidden_topology", ())
        if ht["selected_option"] is None or ht["status"] in ("ambiguous", "unsupported")
        for t in ht["targets"]
    }
    topology_by_target = {}
    for ht in spec.get("hidden_topology", ()):
        for t in ht["targets"]:
            topology_by_target.setdefault(alias_map.get(t, t), []).append(ht["id"])
    obs_by_id = {o["id"]: o for o in spec["observations"]}
    views_by_id = {v["id"]: v for v in spec["views"]}
    axes = {"overall.length": 0, "overall.width": 1, "overall.height": 2}
    result = {}
    for target, record in spec["measurements"].items():
        sel_obs = obs_by_id.get(record["selected_observation"]) if record["selected_observation"] is not None else None
        src_view = views_by_id.get(sel_obs["view"]) if sel_obs is not None and sel_obs["view"] is not None else None
        entry = dict(status="UNKNOWN", expected=record["value"], actual=None, absolute_error=None,
                     relative_error=None, tolerance={"absolute_normalized": absolute, "relative": relative},
                     unit="normalized", reason="", provenance={"reference": spec["reference"]["id"],
                     "observations": record["observations"], "selected_observation": record["selected_observation"],
                     "reference_status": record["status"],
                     "confidence": sel_obs["confidence"] if sel_obs is not None else None,
                     "source_view": sel_obs["view"] if sel_obs is not None else None,
                     "view_length_source": src_view["length_source"] if src_view is not None else None,
                     "objects": [obj.name for obj in objects], "geometry": "base mesh vertices, world transform",
                     "scene_scale_length_m_per_bu": scale, "origin_world_bu": list(origin)})
        result[target] = entry
        if target in semantics:
            entry["provenance"]["target_semantics"] = {
                "kind": semantics[target]["kind"], "axis": semantics[target]["axis"],
            }
        if target in topology_by_target:
            entry["provenance"]["hidden_topology"] = sorted(set(topology_by_target[target]))
        if expected_object_names is not None:
            entry["provenance"]["expected_object_names"] = list(expected_object_names)
        if normalized_scale is not None:
            entry["provenance"]["scale_basis"] = "explicit normalized units per Blender unit; physical size not checked"
            entry["provenance"]["normalized_units_per_bu"] = normalized_scale
            if expected_object_names is None:
                entry["provenance"]["expected_object_names"] = None
        if (record["value"] is None or target in conflicts or target in issues or
                target in unresolved or target in unresolved_topology or record["provisional"]):
            entry["reason"] = "reference unresolved, conflicting, provisional or affected by an issue"
            continue
        if record["status"] == "inferred" and not allow_inferred:
            entry["reason"] = "reference measurement is inferred and allow_inferred is False"
            continue
        if sel_obs is None or sel_obs["confidence"] < min_conf:
            entry["reason"] = "reference observation confidence below min_confidence"
            continue
        if (normalized_scale is not None or expected_object_names is not None) and not scope_matches:
            entry["reason"] = "expected object scope missing or does not match supplied objects"
            continue
        if normalized_scale is None and physical is None:
            entry["reason"] = "owner physical scale unavailable"
            continue
        if target in axes:
            if not complete:
                entry["reason"] = "base mesh vertices unavailable or empty"
                continue
            axis = axes[target]
            raw = max(p[axis] for p in all_points) - min(p[axis] for p in all_points)
        elif target.startswith("landmarks.") and target in resolved_landmarks:
            kind, a, b, raw_target = resolved_landmarks[target]
            if raw_target != target:
                entry["provenance"]["mapped_target_alias"] = raw_target
            axis = 'xyz'.index(target.rsplit('.', 1)[-1])
            if kind == "vertex":
                obj, index = a, b
                coords = points[obj.name]
                if coords is None or index >= len(coords):
                    entry["reason"] = "mapped base mesh vertex unavailable"
                    continue
                raw = (coords[index][axis] - origin[axis]) * (-1 if axis == 1 else 1)
                entry["provenance"]["vertex"] = {"object": obj.name, "index": index}
            else:
                mapped_objs, bound = a, b
                if any(not points[o.name] for o in mapped_objs):
                    entry["reason"] = "mapped base mesh vertex unavailable"
                    continue
                vals = [(p[axis] - origin[axis]) * (-1 if axis == 1 else 1)
                        for o in mapped_objs for p in points[o.name]]
                raw = min(vals) if bound == "min" else max(vals)
                entry["provenance"]["landmark_mapping"] = {
                    "kind": "object_bound", "objects": [o.name for o in mapped_objs],
                    "bound": bound, "axis": "XYZ"[axis],
                }
        elif target.startswith("features.") and target in resolved_features:
            kind, mapped, axis_name, raw_target = resolved_features[target]
            if raw_target != target:
                entry["provenance"]["mapped_target_alias"] = raw_target
            axis = "XYZ".index(axis_name)
            if kind == "object_span":
                if any(not points[o.name] for o in mapped):
                    entry["reason"] = "mapped base mesh vertices unavailable"
                    continue
                vals = [p[axis] for o in mapped for p in points[o.name]]
                raw = max(vals) - min(vals)
                entry["provenance"]["feature_mapping"] = {
                    "kind": "object_span", "objects": [o.name for o in mapped], "axis": axis_name,
                }
            elif kind == "vertex_span":
                (obj_a, idx_a), (obj_b, idx_b) = mapped
                coords_a, coords_b = points[obj_a.name], points[obj_b.name]
                if coords_a is None or coords_b is None or idx_a >= len(coords_a) or idx_b >= len(coords_b):
                    entry["reason"] = "mapped base mesh vertex unavailable"
                    continue
                raw = abs(coords_b[idx_b][axis] - coords_a[idx_a][axis])
                entry["provenance"]["feature_mapping"] = {
                    "kind": "vertex_span",
                    "vertices": [{"object": obj_a.name, "index": idx_a}, {"object": obj_b.name, "index": idx_b}],
                    "axis": axis_name,
                }
            else:
                sec_obj, st_axis, sec_map = mapped
                sec_req = {"target": target, "axis": st_axis, "width_axis": axis_name}
                for src_k, dst_k in (("position", "position_bu"), ("station_bu", "position_bu"),
                                     ("station_m", "position_m"), ("station_normalized", "position_normalized"),
                                     ("station_target", "station_target")):
                    if src_k in sec_map:
                        sec_req[dst_k] = sec_map[src_k]
                for opt_k in ("allow_concave", "contour_mode", "contour_index", "allow_multi_component", "target_metric"):
                    if opt_k in sec_map:
                        sec_req[opt_k] = sec_map[opt_k]
                sec_space = sec_map.get("space", "WORLD")
                sec_eval = sec_map.get("evaluated", False)
                sec_refresh = sec_map.get("refresh", False)
                scan_payload = json.loads(lines_scan_reference(
                    sec_obj, spec, [sec_req], axis=st_axis, width_axis=axis_name,
                    space=sec_space, origin_world_bu=origin, evaluated=sec_eval,
                    refresh=sec_refresh, tolerance={"absolute_normalized": absolute, "relative": relative},
                    scene_scale_length=scale, normalized_units_per_bu=normalized_scale,
                    expected_object_names=([sec_obj.name] if scope_matches and expected_object_names is not None else expected_object_names),
                    min_confidence=min_conf, allow_inferred=allow_inferred,
                ))
                st_row = scan_payload["data"]["stations"][0] if scan_payload["data"]["stations"] else {}
                geom_mode = scan_payload["data"].get("geometry", "base")
                is_fresh = bool(scan_payload["data"].get("fresh", not sec_eval or sec_refresh))
                entry["provenance"]["measurement"] = "lines_scan_section_span"
                entry["provenance"]["geometry"] = geom_mode
                entry["provenance"]["fresh"] = is_fresh
                entry["provenance"]["section_diagnostic"] = st_row.get("diagnostic")
                entry["provenance"]["feature_mapping"] = {
                    "kind": "section",
                    "object": sec_obj.name,
                    "station_axis": st_axis,
                    "width_axis": axis_name,
                    "space": sec_space,
                    "station_position_bu": st_row.get("position"),
                    "station_position_m": st_row.get("position_m"),
                    "geometry": geom_mode,
                    "fresh": is_fresh,
                    "diagnostic": st_row.get("diagnostic"),
                }
                if st_row.get("actual_half_width") is None:
                    entry["reason"] = f"section unmeasurable: {st_row.get('reason') or 'unknown'}"
                    continue
                metric = sec_map.get("target_metric", "width")
                raw = st_row["actual_half_width"] if metric == "half_width" else st_row["actual_width"]
                if not is_fresh:
                    actual_cached = raw * normalized_scale if normalized_scale is not None else raw * scale / physical
                    entry["actual"] = actual_cached
                    entry["reason"] = "evaluated geometry freshness unverified; use refresh=True"
                    continue
        else:
            entry["reason"] = "no supported scene measurement or landmark mapping"
            continue
        actual = raw * normalized_scale if normalized_scale is not None else raw * scale / physical
        error = abs(actual - record["value"])
        threshold = max(absolute, relative * max(abs(actual), abs(record["value"])))
        if (raw != 0 and actual == 0) or not all(math.isfinite(v) for v in (actual, error, threshold)):
            entry["reason"] = "measurement outside usable numeric range"
            continue
        rel_err = error / abs(record["value"]) if record["value"] != 0 and math.isfinite(error / abs(record["value"])) else None
        entry.update(actual=actual, absolute_error=error,
                     relative_error=rel_err,
                     percentage_error=(rel_err * 100.0) if rel_err is not None else None,
                     status="PASS" if error <= threshold else "FAIL",
                     reason="within tolerance" if error <= threshold else "outside tolerance")
    return result


def compare_reference_sections(
    spec,
    obj,
    sections,
    *,
    origin_world_bu=(0.0, 0.0, 0.0),
    axis="X",
    width_axis="Y",
    space="WORLD",
    evaluated=False,
    refresh=False,
    tolerance=None,
    scene_scale_length=None,
    normalized_units_per_bu=None,
    expected_object_names=None,
    min_confidence=0.5,
    allow_inferred=True,
    allow_concave=None,
    contour_mode="single",
    contour_index=None,
    allow_multi_component=False,
    budget_s=2.0,
    max_elements=_lines_core.MAX_ELEMENTS,
):
    """Compare mesh cross-sections against independently calibrated S2 reference targets.

    obj may be a live Blender MESH Object or a pure-Python dict with
    {'vertices': [...], 'faces': [...], 'name': str, 'fresh': bool}.
    Never uses the model's own measured width as expected reference proof.
    """
    _validated_spec(spec)
    if (not isinstance(evaluated, bool) or not isinstance(refresh, bool)
            or (refresh and not evaluated)):
        raise ValueError("invalid evaluated/refresh flags")
    started = time.monotonic()
    check = _lines_core.checker(started, budget_s)

    if isinstance(obj, dict) and "vertices" in obj and "faces" in obj:
        obj_name = obj.get("name", "SuppliedMesh")
        points_in = obj["vertices"]
        faces_in = obj["faces"]
        scale_len = _number(
            scene_scale_length if scene_scale_length is not None else obj.get("scene_scale_length", 1.0),
            "scene_scale_length", positive=True,
        )
        geometry_mode = obj.get("geometry", ("evaluated_refreshed" if refresh else "evaluated_cached") if evaluated else "base")
        fresh = bool(obj.get("fresh", not evaluated or refresh))
    else:
        import bpy
        from .lines_scan import _extract_mesh
        env_tmp = _lines_core.envelope([], None, None, None, None)
        try:
            points_in, faces_in, context = _extract_mesh(obj, space, evaluated, refresh, max_elements, check, env_tmp)
        except Exception as exc:
            code = exc.args[0] if getattr(exc, "args", None) else "invalid_object"
            raise ValueError(f"cannot extract mesh for section comparison: {code}") from exc
        obj_name = obj.name
        scale_len = _number(
            scene_scale_length if scene_scale_length is not None else context.scene.unit_settings.scale_length,
            "scene scale_length", positive=True,
        )
        geometry_mode = ("evaluated_refreshed" if refresh else "evaluated_cached") if evaluated else "base"
        fresh = (not evaluated or refresh)

    try:
        requests, meta = _lines_core._prepare_reference_requests(
            spec, sections, axis, width_axis, space, origin_world_bu, scale_len,
            normalized_units_per_bu, expected_object_names, obj_name, tolerance,
            min_confidence, allow_inferred, allow_concave, contour_mode, contour_index,
            allow_multi_component,
        )
    except _lines_core.Stop as exc:
        raise ValueError(f"invalid reference section request: {exc.args[0]}") from None

    env = _lines_core.reference_envelope(requests, meta, axis, width_axis, space, geometry=geometry_mode)
    try:
        _lines_core.scan_reference_into(env, points_in, faces_in, requests, meta, max_elements, check, fresh=fresh)
    except _lines_core.Stop as exc:
        _lines_core.fail(env, exc.args[0], exc.args[1] if len(exc.args) > 1 else None)

    bu_per_norm = meta["bu_per_normalized_unit"]
    norm_per_bu = meta["normalized_units_per_bu"]
    m_per_norm = meta["metres_per_normalized_unit"]
    out_sections = []
    for req, row in zip(requests, env["data"]["stations"]):
        act_half_bu = row.get("actual_half_width")
        act_width_bu = act_half_bu * 2.0 if act_half_bu is not None else None
        act_width_m = act_width_bu * scale_len if act_width_bu is not None else None
        act_half_m = act_half_bu * scale_len if act_half_bu is not None else None
        act_width_norm = act_width_bu * norm_per_bu if (act_width_bu is not None and norm_per_bu is not None) else None
        act_half_norm = act_width_norm / 2.0 if act_width_norm is not None else None

        exp_width_bu = req["expected_width_bu"]
        exp_half_bu = req["expected_half_width_bu"]
        exp_width_m = req["expected_width_m"]
        exp_half_m = req["expected_half_width_m"]
        exp_width_norm = req["expected_width_normalized"]
        exp_half_norm = req["expected_half_width_normalized"]

        dev_half_bu = row.get("deviation")
        dev_width_bu = (act_width_bu - exp_width_bu) if (act_width_bu is not None and exp_width_bu is not None) else None
        abs_dev_bu = row.get("abs_deviation_width")
        abs_dev_m = abs_dev_bu * scale_len if abs_dev_bu is not None else None
        abs_dev_norm = abs_dev_bu * norm_per_bu if (abs_dev_bu is not None and norm_per_bu is not None) else None
        pct_dev = row.get("pct_deviation")
        rel_err = (pct_dev / 100.0) if pct_dev is not None else None
        tol_w_bu = row.get("tolerance_width")
        tol_h_bu = (tol_w_bu / 2.0) if tol_w_bu is not None else None
        tol_w_m = (tol_w_bu * scale_len) if tol_w_bu is not None else None
        tol_w_norm = (tol_w_bu * norm_per_bu) if (tol_w_bu is not None and norm_per_bu is not None) else None

        out_sections.append({
            "index": req["index"],
            "station_axis": req["axis"],
            "width_axis": req["width_axis"],
            "space": space,
            "position_bu": req["position_bu"],
            "position_m": req["position_m"],
            "position_normalized": req["position_normalized"],
            "target": req["target"],
            "target_metric": req["target_metric"],
            "expected_width_bu": exp_width_bu,
            "expected_half_width_bu": exp_half_bu,
            "expected_width_m": exp_width_m,
            "expected_half_width_m": exp_half_m,
            "expected_width_normalized": exp_width_norm,
            "expected_half_width_normalized": exp_half_norm,
            "actual_width_bu": act_width_bu,
            "actual_half_width_bu": act_half_bu,
            "actual_width_m": act_width_m,
            "actual_half_width_m": act_half_m,
            "actual_width_normalized": act_width_norm,
            "actual_half_width_normalized": act_half_norm,
            "width_min_bu": row.get("width_min"),
            "width_max_bu": row.get("width_max"),
            "deviation_half_width_bu": dev_half_bu,
            "deviation_width_bu": dev_width_bu,
            "abs_deviation_width_bu": abs_dev_bu,
            "abs_deviation_width_m": abs_dev_m,
            "abs_deviation_width_normalized": abs_dev_norm,
            "relative_error": rel_err,
            "pct_deviation": pct_dev,
            "tolerance": {
                "width_bu": tol_w_bu,
                "half_width_bu": tol_h_bu,
                "width_m": tol_w_m,
                "width_normalized": tol_w_norm,
                "declared": meta["tolerance"],
            },
            "provenance": {
                "reference_id": meta["reference_id"],
                "target": req["target"],
                "source_view": req["source_view"],
                "view_kind": req["view_kind"],
                "view_length_source": req["view_length_source"],
                "selected_observation": req["selected_observation"],
                "observations": req["observations"],
                "owner_length_m": meta["owner_length_m"],
                "metres_per_normalized_unit": m_per_norm,
                "scene_scale_length_m_per_bu": scale_len,
                "normalized_units_per_bu": norm_per_bu,
                "bu_per_normalized_unit": bu_per_norm,
            },
            "reference_status": req["reference_status"],
            "qualification": req["qualification"],
            "confidence": req["confidence"],
            "provisional": req["provisional"],
            "uncertainty": list(req["uncertainty"]),
            "geometry": geometry_mode,
            "fresh": fresh,
            "status": row.get("status", "UNKNOWN"),
            "verdict": row.get("verdict", "unknown"),
            "reason": row.get("reason"),
            "diagnostic": row.get("diagnostic"),
        })

    return {
        "reference_id": meta["reference_id"],
        "object": obj_name,
        "geometry": geometry_mode,
        "fresh": fresh,
        "coordinate_frame": {
            "canonical_to_blender_world": meta["coordinate_frame"],
            "space": space,
            "origin_world_bu": meta["origin_world_bu"],
            "scene_scale_length_m_per_bu": scale_len,
            "metres_per_normalized_unit": m_per_norm,
            "normalized_units_per_bu": norm_per_bu,
            "bu_per_normalized_unit": bu_per_norm,
        },
        "tolerance": meta["tolerance"],
        "sections": out_sections,
        "summary": {
            "total_sections": len(out_sections),
            "measured_sections": sum(1 for s in out_sections if s["actual_width_bu"] is not None),
            "passed_sections": sum(1 for s in out_sections if s["status"] == "PASS"),
            "failed_sections": sum(1 for s in out_sections if s["status"] == "FAIL"),
            "unknown_sections": sum(1 for s in out_sections if s["status"] == "UNKNOWN"),
            "whole_shape_certified": False,
        },
    }


def summarize_reference_verification(spec, results, *, include_aliases=False, section_comparisons=None):
    """Build measured-scene target tables, coverage and uncertainty from assert_reference results.

    Never substitutes expected spec values for missing scene measurements.
    """
    _validated_spec(spec)
    if not isinstance(include_aliases, bool):
        raise ValueError("include_aliases must be a boolean")
    if not isinstance(results, dict) or set(results) != set(spec["measurements"]):
        raise ValueError("results must match spec measurement targets")
    physical = spec["physical_scale"]["metres_per_normalized_unit"]
    semantics = spec.get("target_semantics", {})
    measurements_normalized = {}
    measurements_m = {}
    for target in sorted(results):
        entry = results[target]
        if not isinstance(entry, dict) or entry.get("status") not in ("PASS", "FAIL", "UNKNOWN"):
            raise ValueError("invalid assertion result entry")
        actual = entry.get("actual")
        if actual is not None:
            actual = _number(actual, "actual measurement")
        actual_m = None
        if actual is not None and physical is not None:
            actual_m = _number(actual * physical, "physical measurement")
        measurements_normalized[target] = actual
        measurements_m[target] = actual_m
        if include_aliases and target in semantics:
            for alias in semantics[target].get("aliases", ()):
                measurements_normalized[alias] = actual
                measurements_m[alias] = actual_m
    non_scale = [t for t in sorted(results) if t != "overall.length"]
    measured_non_scale = [t for t in non_scale if measurements_normalized[t] is not None]
    summary = {
        "reference_id": spec["reference"]["id"],
        "measurements_normalized": measurements_normalized,
        "measurements_m": measurements_m,
        "coverage": {
            "total_targets": len(results),
            "non_scale_targets": len(non_scale),
            "measured_targets": [t for t in sorted(results) if measurements_normalized[t] is not None],
            "measured_non_scale_count": len(measured_non_scale),
            "non_scale_coverage_ratio": (len(measured_non_scale) / len(non_scale)) if non_scale else None,
            "unmapped_targets": [t for t in sorted(results)
                                 if results[t].get("reason") == "no supported scene measurement or landmark mapping"],
            "passed_targets": [t for t in sorted(results) if results[t].get("status") == "PASS"],
            "failed_targets": [t for t in sorted(results) if results[t].get("status") == "FAIL"],
            "unknown_targets": [t for t in sorted(results) if results[t].get("status") == "UNKNOWN"],
        },
        "uncertainty": {
            "conflicts": [c["target"] for c in spec["conflicts"]],
            "issues": [i["id"] for i in spec["issues"]],
            "inferred_targets": [t for t, rec in sorted(spec["measurements"].items()) if rec.get("status") == "inferred"],
            "hidden_topology": [
                {"id": ht["id"], "feature": ht["feature"], "status": ht["status"],
                 "selected_option": ht["selected_option"], "targets": list(ht["targets"])}
                for ht in spec.get("hidden_topology", ())
            ],
            "whole_shape_certified": False,
        },
    }
    if section_comparisons is not None:
        if not isinstance(section_comparisons, dict) or "sections" not in section_comparisons or "summary" not in section_comparisons:
            raise ValueError("invalid section_comparisons structure")
        summary["section_comparisons"] = {
            "geometry": section_comparisons.get("geometry"),
            "fresh": section_comparisons.get("fresh"),
            "summary": dict(section_comparisons["summary"], whole_shape_certified=False),
            "sections": list(section_comparisons["sections"]),
        }
    return summary

