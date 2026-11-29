# SPDX-License-Identifier: GPL-3.0-or-later
"""One subject against one explicitly identified support (architecture r3 §4).

Inputs are already in world space. No scene access, extraction, BVH creation,
or Blender imports occur here. ``spatial_map`` returns the capped UTF-8 JSON
text directly. The caster must represent the supplied support mesh.
"""

from dataclasses import dataclass
from itertools import combinations
import json
import math
import time


FLOAT32_MAX = float.fromhex("0x1.fffffep+127")
MAX_BYTES = 3072
MAX_TRIANGLES = 25_000
MAX_VERTICES = 50_000
MAX_LOOPS = 150_000
MAX_CANDIDATES = 75_000
MAX_RAYS = 32
BUDGET_SECONDS = 2.0
CLASSES = ("within_tolerance", "sampled_gap", "surface_above_sample")


@dataclass(frozen=True)
class WorldMesh:
    """Identity dict {name, uid}, XYZ vertices, triangle index triples.

    Vertices and triangles must be sized lists or tuples. They are read only;
    construction does not validate or copy them, so limits precede scanning.
    """

    identity: dict
    vertices: list | tuple
    triangles: list | tuple


class _Stop(Exception):
    def __init__(self, code, partial=False):
        self.code = code
        self.partial = partial


def _real(value, code):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Stop(code)
    try:
        value = float(value)
    except (OverflowError, ValueError):
        raise _Stop(code) from None
    if not math.isfinite(value):
        raise _Stop(code)
    return value


def _shape(value, required, optional=(), code="invalid_request"):
    if not isinstance(value, dict) or not set(required) <= value.keys():
        raise _Stop(code)
    if value.keys() - set(required) - set(optional):
        raise _Stop(code)


def _name(value, code):
    if not isinstance(value, str) or not value or "\0" in value:
        raise _Stop(code)
    try:
        size = len(value.encode("utf-8"))
    except UnicodeError:
        raise _Stop(code) from None
    if size > 256:
        raise _Stop(code)
    return value


def _uid(value, code):
    if (not isinstance(value, str) or not value or len(value) > 20
            or any(c not in "0123456789" for c in value)
            or (len(value) > 1 and value[0] == "0")
            or int(value) > (1 << 64) - 1):
        raise _Stop(code)
    return value


def _identity(value, code="invalid_request"):
    _shape(value, ("name", "uid"), code=code)
    return {"name": _name(value["name"], code), "uid": _uid(value["uid"], code)}


def _context(value, code="invalid_request"):
    _shape(value, ("scene_uid", "view_layer", "frame", "subframe"), code=code)
    frame = value["frame"]
    if type(frame) is not int or not -(1 << 31) <= frame < (1 << 31):
        raise _Stop(code)
    subframe = _real(value["subframe"], code)
    if not 0 <= subframe <= 1:
        raise _Stop(code)
    return {"scene_uid": _uid(value["scene_uid"], code),
            "view_layer": _name(value["view_layer"], code),
            "frame": frame, "subframe": subframe}


def _envelope():
    return {
        "schema": "aiball3d.spatial_map/1", "state": "complete",
        "sample_assessment": "unknown", "context": None,
        "subject": None, "support": None,
        "units": {"system": None, "metres_per_bu": None},
        "tolerance": {"bu": None, "m": None}, "precision_bu": None,
        "bounds_bu": {"subject": None, "support": None},
        "method": "lowest_band_xy_samples",
        "sample_counts": {"candidates": None, "planned": 0, "cast": 0,
                          **dict.fromkeys(CLASSES, 0), "missed": 0},
        "clearance_bu": None, "clearance_m": None, "elapsed_ms": 0,
        "reasons": [], "error": None, "omitted": [],
    }


def _encode(result):
    def encode():
        return json.dumps(result, ensure_ascii=False, allow_nan=False,
                          separators=(",", ":"))

    text = encode()
    if len(text.encode("utf-8")) > MAX_BYTES:
        if result["context"] is not None:
            result["context"]["view_layer"] = None
        for key in ("subject", "support"):
            if result[key] is not None:
                result[key]["name"] = None
        result["omitted"].append("names")
        text = encode()
    if len(text.encode("utf-8")) > MAX_BYTES:
        result["bounds_bu"] = None
        result["omitted"].append("bounds_bu")
        text = encode()
    # Fixed keys, bounded IDs/counts and finite binary64 numbers bound this
    # envelope after the two prescribed drops. Never silently slice JSON.
    if len(text.encode("utf-8")) > MAX_BYTES:
        raise AssertionError("spatial map bounded envelope exceeded byte cap")
    return text


def _units(request, system, scale):
    if system == "NONE":
        if "tolerance_m" in request or "tolerance_bu" not in request:
            raise _Stop("invalid_units")
        bu = _real(request["tolerance_bu"], "invalid_units")
        metres = scale = None
    elif system in ("METRIC", "IMPERIAL"):
        if "tolerance_bu" in request:
            raise _Stop("invalid_units")
        scale = _real(scale, "invalid_units")
        metres = _real(request.get("tolerance_m", 0.002), "invalid_units")
        if scale <= 0:
            raise _Stop("invalid_units")
        bu = metres / scale
    else:
        raise _Stop("invalid_units")
    if not math.isfinite(bu) or bu <= 0 or (metres is not None and metres <= 0):
        raise _Stop("invalid_units")
    return {"system": system, "metres_per_bu": scale}, {"bu": bu, "m": metres}


def _sizes(subject, support):
    for mesh in (subject, support):
        if not isinstance(mesh, WorldMesh):
            raise _Stop("unsupported_geometry")
        if (not isinstance(mesh.vertices, (list, tuple))
                or not isinstance(mesh.triangles, (list, tuple))):
            raise _Stop("invalid_geometry")
        if not mesh.vertices or not mesh.triangles:
            raise _Stop("invalid_geometry")
    if (any(len(m.triangles) > MAX_TRIANGLES for m in (subject, support))
            or sum(len(m.vertices) for m in (subject, support)) > MAX_VERTICES
            or sum(3 * len(m.triangles) for m in (subject, support)) > MAX_LOOPS
            or len(subject.vertices) + len(subject.triangles) > MAX_CANDIDATES):
        raise _Stop("geometry_limit", partial=True)


def _geometry(mesh, check):
    vertices = []
    for i, vertex in enumerate(mesh.vertices):
        if i % 256 == 0:
            check()
        if not isinstance(vertex, (list, tuple)) or len(vertex) != 3:
            raise _Stop("invalid_geometry")
        point = tuple(_real(v, "invalid_geometry") for v in vertex)
        if any(abs(v) > FLOAT32_MAX for v in point):
            raise _Stop("invalid_geometry")
        vertices.append(point)
    for i, triangle in enumerate(mesh.triangles):
        if i % 256 == 0:
            check()
        if (not isinstance(triangle, (list, tuple)) or len(triangle) != 3
                or any(type(j) is not int or not 0 <= j < len(vertices)
                       for j in triangle)):
            raise _Stop("invalid_geometry")
    low = [min(p[k] for p in vertices) for k in range(3)]
    high = [max(p[k] for p in vertices) for k in range(3)]
    return vertices, {"min": low, "max": high,
                      "dimensions": [b - a for a, b in zip(low, high)]}


def _samples(vertices, triangles, band_top, check):
    candidates = {}

    def add(point):
        x, y, z = point
        if z <= band_top:
            # Canonicalize signed zero as well as merging its equal XY key.
            xy = (x if x else 0.0, y if y else 0.0)
            candidates[xy] = min(z, candidates.get(xy, z))

    for i, point in enumerate(vertices):
        if i % 256 == 0:
            check()
        add(point)
    for i, triangle in enumerate(triangles):
        if i % 256 == 0:
            check()
        add(tuple(sum(vertices[j][k] for j in triangle) / 3 for k in range(3)))
    check()
    ordered = sorted(candidates)
    count = len(ordered)
    if count > MAX_RAYS:
        ordered = [ordered[i * (count - 1) // (MAX_RAYS - 1)]
                   for i in range(MAX_RAYS)]
    return [(x, y, candidates[(x, y)]) for x, y in ordered], count


def _covered(points, precision):
    if len(points) < 3:
        return False
    span = max(max(p[k] for p in points) - min(p[k] for p in points)
               for k in (0, 1))
    threshold = precision * span
    return any(abs((b[0] - a[0]) * (c[1] - a[1])
                   - (b[1] - a[1]) * (c[0] - a[0])) > threshold
               for a, b, c in combinations(points, 3))


def spatial_map(request, observed_context, subject, support, *, unit_system,
                scale_length=None, caster, clock=time.monotonic, start_time=None):
    """Return compact JSON for architecture r3's direct request.

    ``caster(x, y, z_top, z_bottom)`` returns the highest support hit Z or
    None. ``start_time`` optionally carries the adapter's operation entry on
    the same monotonic clock; extraction time then consumes the same budget.
    No input is modified. Exceptions from the backend become backend_error.
    """
    result = _envelope()
    started = None
    last_time = None

    def now():
        nonlocal last_time
        value = _real(clock(), "backend_error")
        if last_time is not None and value < last_time:
            raise _Stop("backend_error")
        last_time = value
        return value

    def check():
        if now() - started >= BUDGET_SECONDS:
            raise _Stop("deadline", partial=True)

    try:
        entry = now()
        started = entry if start_time is None else _real(start_time, "backend_error")
        if started > entry:
            raise _Stop("backend_error")
        check()
        _shape(request, ("context", "subject", "support"),
               ("tolerance_m", "tolerance_bu"))
        result["context"] = _context(request["context"])
        result["subject"] = _identity(request["subject"])
        result["support"] = _identity(request["support"])
        if (result["subject"]["uid"] == result["support"]["uid"]
                or result["subject"]["name"] == result["support"]["name"]
                or ("tolerance_m" in request and "tolerance_bu" in request)):
            raise _Stop("invalid_request")
        # Bad numeric request shapes are invalid_request; unit compatibility
        # and non-positive tolerances are invalid_units.
        for key in ("tolerance_m", "tolerance_bu"):
            if key in request:
                _real(request[key], "invalid_request")
        if result["context"] != _context(observed_context, "context_mismatch"):
            raise _Stop("context_mismatch")
        for key, mesh in (("subject", subject), ("support", support)):
            if not isinstance(mesh, WorldMesh):
                raise _Stop("unsupported_geometry")
            if result[key] != _identity(mesh.identity, "target_mismatch"):
                raise _Stop("target_mismatch")
        result["units"], result["tolerance"] = _units(request, unit_system, scale_length)
        check()
        _sizes(subject, support)
        sv, result["bounds_bu"]["subject"] = _geometry(subject, check)
        _, result["bounds_bu"]["support"] = _geometry(support, check)
        check()
        magnitude = max(1.0, *(abs(v) for b in result["bounds_bu"].values()
                              for edge in (b["min"], b["max"]) for v in edge))
        precision = math.ldexp(4.0, math.frexp(magnitude)[1] - 24)
        result["precision_bu"] = precision
        bounds = result["bounds_bu"]["support"]
        top, bottom = bounds["max"][2] + precision, bounds["min"][2] - precision
        if any(abs(v) > FLOAT32_MAX for v in (top, bottom)):
            raise _Stop("invalid_geometry")
        tolerance = result["tolerance"]["bu"]
        if tolerance < precision:
            result["reasons"].append("tolerance_below_precision")
        else:
            points, count = _samples(sv, subject.triangles,
                                     result["bounds_bu"]["subject"]["min"][2] + tolerance,
                                     check)
            counts = result["sample_counts"]
            counts.update(candidates=count, planned=len(points))
            check()
            if not _covered(points, precision):
                result["reasons"].append("insufficient_coverage")
            else:
                for x, y, z in points:
                    check()
                    counts["cast"] += 1
                    hit = caster(x, y, top, bottom)
                    if hit is None:
                        counts["missed"] += 1
                        if "ray_miss" not in result["reasons"]:
                            result["reasons"].append("ray_miss")
                    else:
                        hit = _real(hit, "backend_error")
                        if not bottom <= hit <= top:
                            raise _Stop("backend_error")
                        clearance = z - hit
                        kind = ("within_tolerance" if abs(clearance) <= tolerance
                                else "sampled_gap" if clearance > tolerance
                                else "surface_above_sample")
                        counts[kind] += 1
                        old = result["clearance_bu"]
                        result["clearance_bu"] = {
                            "min": min(clearance, old["min"]) if old else clearance,
                            "max": max(clearance, old["max"]) if old else clearance}
                        scale = result["units"]["metres_per_bu"]
                        if scale is not None:
                            converted = {k: v * scale for k, v in result["clearance_bu"].items()}
                            if any(not math.isfinite(v) or (v == 0 and result["clearance_bu"][k] != 0)
                                   for k, v in converted.items()):
                                result["clearance_m"] = None
                                raise _Stop("invalid_units")
                            result["clearance_m"] = converted
                    check()
                if not counts["missed"]:
                    kinds = [kind for kind in CLASSES if counts[kind]]
                    result["sample_assessment"] = kinds[0] if len(kinds) == 1 else "mixed"
        check()
    except _Stop as stop:
        result["sample_assessment"] = "unknown"
        result["state"] = "partial" if stop.partial else "error"
        if stop.partial:
            result["reasons"].append(stop.code)
        else:
            result["error"] = stop.code
    except Exception:
        result.update(state="error", sample_assessment="unknown", error="backend_error")
    try:
        finished = now()
        elapsed = max(0.0, finished - started) if started is not None else 0.0
        result["elapsed_ms"] = (2**31 - 1 if elapsed >= (2**31 - 1) / 1000
                                else math.floor(elapsed * 1000))
        if elapsed >= BUDGET_SECONDS and result["state"] == "complete":
            result.update(state="partial", sample_assessment="unknown")
            result["reasons"].append("deadline")
    except Exception:
        result.update(state="error", sample_assessment="unknown", error="backend_error")
    return _encode(result)
