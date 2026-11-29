# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure calculations for declared-point camera checks and phase/beat pacing."""
import math


def point_result(x, y, depth, near, far, margin):
    """Normalized frame and clip predicates; no occlusion or mesh inference."""
    edges = [x, 1 - x, y, 1 - y]
    inside = all(v >= margin for v in edges)
    clipped = near <= depth <= far
    return dict(position=[x, y], depth=depth, edges=edges,
                inside_safe_frame=inside, inside_clip=clipped)


def crosses_cut(a, b, cuts):
    return any(a < cut <= b for cut in cuts)


def velocity(a, b, seconds):
    return math.dist(a, b) / seconds


def projected_bounds_result(projected_corners, near, far, *, is_persp=True):
    """Project 8 evaluated bounding-box corners into normalized frame metrics.

    Conservative AABB projection only; does not test occlusion. Returns
    (dict_or_None, unavailable_reason_or_None).
    """
    if len(projected_corners) != 8:
        return None, 'invalid_bounds'
    xs, ys, zs = [], [], []
    for corner in projected_corners:
        if len(corner) != 3 or not all(isinstance(v, (int, float)) and math.isfinite(v) for v in corner):
            return None, 'nonfinite_projection'
        xs.append(float(corner[0]))
        ys.append(float(corner[1]))
        zs.append(float(corner[2]))
    if is_persp:
        if all(z <= 0.0 for z in zs):
            return None, 'behind_camera'
        if any(z <= 0.0 for z in zs):
            return None, 'straddles_camera_plane'
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    min_z, max_z = min(zs), max(zs)
    raw_w = max_x - min_x
    raw_h = max_y - min_y
    projected_size = max(raw_w, raw_h)
    if not (math.isfinite(raw_w) and math.isfinite(raw_h) and math.isfinite(projected_size)):
        return None, 'nonfinite_projection'
    in_clip = not (max_z < near or min_z > far)
    if not in_clip:
        screen_coverage = 0.0
    else:
        cx0 = max(0.0, min(1.0, min_x))
        cx1 = max(0.0, min(1.0, max_x))
        cy0 = max(0.0, min(1.0, min_y))
        cy1 = max(0.0, min(1.0, max_y))
        screen_coverage = max(0.0, cx1 - cx0) * max(0.0, cy1 - cy0)
    return dict(
        projected_width=raw_w,
        projected_height=raw_h,
        projected_size=projected_size,
        screen_coverage=screen_coverage,
        in_clip=in_clip,
        method='evaluated_bound_box_corners',
    ), None


def phase_pacing(phase, intervals, sampled_frames, requested_frames,
                 *, default_max_avg=None, default_max_peak=None):
    """Compute time-weighted average and peak camera speed within a phase."""
    start, end = phase['start'], phase['end']
    in_phase = [iv for iv in intervals if start <= iv['f0'] and iv['f1'] <= end]
    cut_excluded = sum(1 for iv in in_phase if iv['crossed_cut'])
    continuous = [iv for iv in in_phase if not iv['crossed_cut']]
    valid = [iv for iv in continuous if iv['speed'] is not None and math.isfinite(iv['speed']) and iv['dt'] > 0]
    bad_motion = any(iv['speed'] is None or not math.isfinite(iv['speed']) for iv in continuous)
    valid_ang = [iv for iv in continuous if iv['angular_speed'] is not None and math.isfinite(iv['angular_speed']) and iv['dt'] > 0]

    req_in_phase = [f for f in requested_frames if start <= f <= end]
    samp_set = set(sampled_frames)
    samp_in_phase = [f for f in sampled_frames if start <= f <= end]
    boundaries_sampled = (start in samp_set) and (end in samp_set)
    all_req_sampled = len(samp_in_phase) == len(req_in_phase)

    avg_speed = peak_speed = peak_frames = None
    if valid:
        total_dist = sum(iv['distance'] for iv in valid)
        total_dt = sum(iv['dt'] for iv in valid)
        if math.isfinite(total_dist) and total_dt > 0:
            avg_speed = total_dist / total_dt
            if not math.isfinite(avg_speed):
                avg_speed = None
        peak_iv = max(valid, key=lambda iv: iv['speed'])
        peak_speed = peak_iv['speed']
        peak_frames = [peak_iv['f0'], peak_iv['f1']]

    avg_ang = peak_ang = peak_ang_frames = None
    if valid_ang:
        total_ang = sum(iv['angle'] for iv in valid_ang)
        total_ang_dt = sum(iv['dt'] for iv in valid_ang)
        if math.isfinite(total_ang) and total_ang_dt > 0:
            avg_ang = total_ang / total_ang_dt
            if not math.isfinite(avg_ang):
                avg_ang = None
        peak_a = max(valid_ang, key=lambda iv: iv['angular_speed'])
        peak_ang = peak_a['angular_speed']
        peak_ang_frames = [peak_a['f0'], peak_a['f1']]

    complete = bool(valid) and all_req_sampled and boundaries_sampled and not bad_motion
    max_avg = phase.get('max_avg_speed')
    if max_avg is None:
        max_avg = default_max_avg
    min_avg = phase.get('min_avg_speed')
    max_peak = phase.get('max_peak_speed')
    if max_peak is None:
        max_peak = default_max_peak

    has_threshold = any(v is not None for v in (max_avg, min_avg, max_peak))
    if not has_threshold:
        verdict = 'UNKNOWN'
    else:
        failed = (
            (max_avg is not None and avg_speed is not None and avg_speed > max_avg)
            or (min_avg is not None and avg_speed is not None and avg_speed < min_avg)
            or (max_peak is not None and peak_speed is not None and peak_speed > max_peak)
        )
        if failed:
            verdict = 'FAIL'
        elif complete and avg_speed is not None and peak_speed is not None:
            verdict = 'PASS'
        else:
            verdict = 'UNKNOWN'

    observed = dict(
        range=[start, end],
        intervals=len(valid),
        cuts=cut_excluded,
        bounded=boundaries_sampled,
        avg_speed=avg_speed,
        peak_speed=peak_speed,
        peak_frames=peak_frames,
        avg_ang=avg_ang,
        peak_ang=peak_ang,
    )
    expected = None
    if has_threshold:
        expected = {k: v for k, v in dict(
            max_avg_speed=max_avg, min_avg_speed=min_avg, max_peak_speed=max_peak
        ).items() if v is not None}
    reason = 'phase_intervals' if complete else 'phase_coverage_limited'
    return observed, expected, verdict, reason, complete


def beat_pacing(beat, intervals, sampled_frames):
    """Measure camera speed approaching and leaving an explicit beat frame."""
    b = beat['frame']
    samp_set = set(sampled_frames)
    if b not in samp_set:
        observed = dict(
            sampled=False,
            approach_speed=None,
            leave_speed=None,
            speed_delta=None,
            approach_frames=None,
            leave_frames=None,
            cuts=[False, False],
        )
        return observed, None, 'UNKNOWN', 'beat_coverage_limited', False

    prev_iv = next((iv for iv in intervals if iv['f1'] == b), None)
    next_iv = next((iv for iv in intervals if iv['f0'] == b), None)
    cut_before = bool(prev_iv and prev_iv['crossed_cut'])
    cut_after = bool(next_iv and next_iv['crossed_cut'])

    approach_speed = prev_iv['speed'] if (prev_iv and not cut_before) else None
    leave_speed = next_iv['speed'] if (next_iv and not cut_after) else None
    approach_ang = prev_iv['angular_speed'] if (prev_iv and not cut_before) else None
    leave_ang = next_iv['angular_speed'] if (next_iv and not cut_after) else None

    speed_delta = (
        leave_speed - approach_speed
        if (approach_speed is not None and leave_speed is not None)
        else None
    )

    complete = (approach_speed is not None and leave_speed is not None)
    max_delta = beat.get('max_speed_change')
    if max_delta is None:
        verdict = 'UNKNOWN'
    elif speed_delta is not None and abs(speed_delta) > max_delta:
        verdict = 'FAIL'
    elif complete:
        verdict = 'PASS'
    else:
        verdict = 'UNKNOWN'

    if complete:
        reason = 'adjacent_intervals'
    elif cut_before or cut_after:
        reason = 'beat_cut_boundary'
    else:
        reason = 'beat_coverage_limited'

    observed = dict(
        sampled=True,
        approach_speed=approach_speed,
        leave_speed=leave_speed,
        speed_delta=speed_delta,
        approach_ang=approach_ang,
        leave_ang=leave_ang,
        approach_frames=[prev_iv['f0'], prev_iv['f1']] if prev_iv else None,
        leave_frames=[next_iv['f0'], next_iv['f1']] if next_iv else None,
        cuts=[cut_before, cut_after],
    )
    expected = dict(max_speed_change=max_delta) if max_delta is not None else None
    return observed, expected, verdict, reason, complete
