# SPDX-License-Identifier: GPL-3.0-or-later
"""Explicit, bounded motion verification in world BU on Blender's main thread.

Independently implements evaluated-pose and interval-velocity measurement ideas
from EL4CTEO/blender-skills (MIT), skills/blender-animation/scripts/loop_check.py.
No source copied, loop seam interface, animation edits or automatic fixes.
"""
import json
import math
import threading

from . import _animation_sampling as sampling
from ._compat import is_supported_blender

MAX_BYTES = 3072


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False)


def _envelope():
    return dict(schema='blenderbot.result/0', tool='motion_check', ok=True,
        blender_version=None, library_version='0.1.0', elapsed_s=None, checks_run=[],
        summary=dict(observation_complete=False, output_complete=True,
                     verdict_counts=dict.fromkeys(('PASS', 'FAIL', 'WARN', 'UNKNOWN'), 0)),
        data={}, error=None, truncated=dict(shown=0, total=None, complete=False,
            reasons=[], narrow_by=['probes', 'frames', 'contacts']))


def _finish(result, rows, reasons):
    complete = result['ok'] and not reasons
    output_reasons = set()
    # Mark shortened names without losing the session UID.
    def shortened(value):
        if isinstance(value, dict):
            return value.get('truncated') is True or any(shortened(v) for v in value.values())
        if isinstance(value, (list, tuple)):
            return any(shortened(v) for v in value)
        return False
    if shortened(rows):
        output_reasons.add('text_limit')
    counts = dict.fromkeys(('PASS', 'FAIL', 'WARN', 'UNKNOWN'), 0)
    for row in rows:
        counts[row['verdict']] += 1
    result['summary'].update(verdict_counts=counts, observation_complete=complete,
        observed_rows=len(rows), counts_are_lower_bounds=not complete)
    result['truncated']['total'] = len(rows) if complete else None
    result['data']['items'] = rows[:]
    def update():
        result['summary']['output_complete'] = not output_reasons
        result['truncated'].update(shown=len(result['data']['items']),
            complete=complete and not output_reasons, reasons=sorted(reasons | output_reasons))
    update()
    while len(_json(result).encode('utf-8')) > MAX_BYTES and result['data']['items']:
        result['data']['items'].pop()
        output_reasons.add('bytes')
        update()
    return _json(result)


def _metrics(probes, frames, samples, contacts, floor_z, max_speed,
             max_angular_speed, tolerance, seconds_per_frame):
    rows, reasons = [], set()
    def row(code, verdict, subject, observed, expected=None, reason='requested_samples_only'):
        rows.append(dict(code=code, verdict=verdict, subject=subject,
                         observed=observed, expected=expected, reason=reason))
    def predicate(code, subject, value, limit, complete, observed):
        verdict = ('FAIL' if value is not None and value > limit else
                   'PASS' if complete and value is not None else 'UNKNOWN')
        row(code, verdict, subject, observed, limit,
            'requested_samples_only' if complete else 'incomplete_or_insufficient_samples')
    for index, p in enumerate(probes):
        subject = dict(p['subject'], probe=index)
        points = [(frame, values[index][0]) for frame, values in samples if values[index][0] is not None]
        all_points = len(points) == len(frames)
        minimum = min(points, key=lambda x: x[1][2]) if points else None
        spans = [[min(v[i] for _, v in points), max(v[i] for _, v in points)] for i in range(3)] if points else None
        speeds, angular = [], []
        speed_bad = angular_bad = False
        # Only consecutive requested frames: never bridge a missing observation.
        for (f0, a), (f1, b) in zip(samples, samples[1:]):
            dt = (f1 - f0) * seconds_per_frame
            pa, qa, _ = a[index]
            pb, qb, _ = b[index]
            distance = math.dist(pa, pb) if pa is not None and pb is not None else None
            angle = sampling.angle(qa, qb)
            speed = distance / dt if distance is not None and dt > 0 else None
            omega = angle / dt if angle is not None and dt > 0 else None
            if speed is not None and sampling.number(speed):
                speeds.append((speed, [f0, f1]))
            else:
                speed_bad = True
            if omega is not None and sampling.number(omega):
                angular.append((omega, [f0, f1]))
            else:
                angular_bad = True
        peak = max(speeds, key=lambda x: x[0]) if speeds else (None, None)
        spin = max(angular, key=lambda x: x[0]) if angular else (None, None)
        if speed_bad or angular_bad:
            reasons.add('unmeasurable_velocity')
        row('MOTION', 'UNKNOWN', subject, dict(samples=len(points), spans=spans,
            min_z=None if minimum is None else minimum[1][2], min_z_frame=None if minimum is None else minimum[0],
            max_speed=peak[0], speed_frames=peak[1], max_angular_speed=spin[0], angular_frames=spin[1]),
            reason='sampled_facts; sparse_motion_and_full_turns_can_alias')
        if floor_z is not None:
            penetration = max(0.0, floor_z - minimum[1][2]) if minimum else None
            if penetration is not None and not sampling.number(penetration):
                penetration = None
                reasons.add('numeric_range')
            predicate('FLOOR', subject, penetration, tolerance, all_points,
                dict(penetration=penetration, frame=minimum[0] if minimum else None, floor_z=floor_z))
        if max_speed is not None:
            predicate('SPEED', subject, peak[0], max_speed,
                      all_points and not speed_bad and len(frames) > 1,
                      dict(max=peak[0], frames=peak[1]))
        if max_angular_speed is not None:
            predicate('ANGULAR_SPEED', subject, spin[0], max_angular_speed,
                      len(angular) == len(frames) - 1 and len(frames) > 1 and not angular_bad,
                      dict(max=spin[0], frames=spin[1]))
        for ci, c in enumerate(contacts):
            if c['probe'] != index:
                continue
            requested = [f for f in frames if c['start'] <= f <= c['end']]
            stance = [(f, v) for f, v in points if c['start'] <= f <= c['end']]
            complete = len(stance) == len(requested)
            baseline = stance[0][1] if stance and stance[0][0] == c['start'] else None
            drift = height = (None, None)
            if baseline is not None:
                drift = max((math.dist(v[:2], baseline[:2]), f) for f, v in stance)
                base_z = floor_z if floor_z is not None else baseline[2]
                height = max((abs(v[2] - base_z), f) for f, v in stance)
            if any(value is not None and not sampling.number(value) for value, _ in (drift, height)):
                drift = height = (None, None)
                reasons.add('numeric_range')
            contact_subject = dict(probe=index, contact=ci, interval=[c['start'], c['end']])
            predicate('CONTACT_SLIDE', contact_subject, drift[0], c['slide_tolerance'], complete,
                      dict(max=drift[0], frame=drift[1], samples=len(stance)))
            predicate('CONTACT_HEIGHT', contact_subject, height[0], c['height_tolerance'], complete,
                      dict(max=height[0], frame=height[1], reference='floor_z' if floor_z is not None else 'start_z'))
    return rows, reasons


def motion_check(probes, *, frames, allow_evaluation=False, floor_z=None, contacts=(),
                 max_speed=None, max_angular_speed=None, tolerance=0.001, budget_s=2.0):
    """Inspect 1–8 declared points at 1–32 scene frames; return <=3072-byte JSON.

    allow_evaluation=True acknowledges frame/graph/restore handler effects; task
    authorization remains the caller's responsibility. Budget is cooperative,
    never a preemption guarantee. No animation writes or automatic retry.
    """
    result, rows, reasons = _envelope(), [], set()
    try:
        if allow_evaluation is not True:
            raise sampling.SamplingError('evaluation_not_authorized')
        frames = sampling.validate(probes, frames, contacts, floor_z, max_speed,
                                   max_angular_speed, tolerance, budget_s)
        if threading.current_thread() is not threading.main_thread():
            raise sampling.SamplingError('main_thread_required')
        import bpy
        if not is_supported_blender(bpy.app.version):
            raise sampling.SamplingError('unsupported_blender')
        result['blender_version'] = bpy.app.version_string
        scene, view, prepared = sampling.prepare(bpy, probes, frames)
        spf = scene.render.fps_base / scene.render.fps
        result['data'].update(time=dict(range=[scene.frame_start, scene.frame_end],
            frame=scene.frame_current, subframe=scene.frame_subframe, fps=scene.render.fps,
            fps_base=scene.render.fps_base, seconds_per_frame=spf),
            units=dict(distance='world BU', speed='BU/s', angle='radians', angular_speed='rad/s',
                       system=scene.unit_settings.system, scale_length=scene.unit_settings.scale_length),
            coverage='declared_points_only; no_between_sample_or_solver_guarantee; indirect_simulation_not_certified',
            requested_samples=len(frames), completed_samples=0)
        result['checks_run'] = ['motion'] + (['floor'] if floor_z is not None else [])
        result['checks_run'] += (['speed'] if max_speed is not None else [])
        result['checks_run'] += (['angular_speed'] if max_angular_speed is not None else [])
        result['checks_run'] += (['contacts'] if contacts else [])
        samples, state, sample_reasons, error = sampling.sample(bpy, scene, view, prepared, frames, budget_s)
        result['data'].update(sampling=state, completed_samples=len(samples))
        reasons.update(sample_reasons)
        if error:
            result.update(ok=False, error=dict(type=error))
        rows, metric_reasons = _metrics(prepared, frames, samples, contacts, floor_z,
            max_speed, max_angular_speed, tolerance, spf)
        reasons.update(metric_reasons)
    except sampling.SamplingError as exc:
        code = exc.args[0]
        reasons.add(code)
        result.update(ok=False, error=dict(type=code))
    except ImportError:
        reasons.add('blender_unavailable')
        result.update(ok=False, error=dict(type='blender_unavailable'))
    except Exception:
        reasons.add('backend_error')
        result.update(ok=False, error=dict(type='backend_error'))
    return _finish(result, rows, reasons)
