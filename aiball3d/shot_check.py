# SPDX-License-Identifier: GPL-3.0-or-later
"""Opt-in evaluated camera and declared landmark verification, without occlusion."""
import math
import threading
from . import _animation_sampling as s
from . import _shot_math as m
from ._compat import is_supported_blender
from .motion_check import _envelope, _finish


def _validate_pacing(phases, beats, measure_subject_framing,
                     max_phase_avg_speed, max_phase_peak_speed, max_projected_size_rate):
    if (type(phases) not in (list, tuple) or len(phases) > 16
            or type(beats) not in (list, tuple) or len(beats) > 32
            or type(measure_subject_framing) is not bool
            or any(v is not None and not s.number(v, positive=True)
                   for v in (max_phase_avg_speed, max_phase_peak_speed, max_projected_size_rate))):
        raise s.SamplingError('invalid_input')
    phase_names = set()
    norm_phases = []
    allowed_phase = {'name', 'start', 'end', 'max_avg_speed', 'min_avg_speed', 'max_peak_speed'}
    for ph in phases:
        if (type(ph) is not dict or not {'name', 'start', 'end'} <= set(ph)
                or not set(ph) <= allowed_phase
                or type(ph['name']) is not str or not 1 <= len(ph['name']) <= 128
                or ph['name'] in phase_names
                or not s.number(ph['start']) or not s.number(ph['end'])
                or ph['start'] >= ph['end']):
            raise s.SamplingError('invalid_input')
        max_avg = ph.get('max_avg_speed')
        min_avg = ph.get('min_avg_speed')
        max_peak = ph.get('max_peak_speed')
        if ((max_avg is not None and not s.number(max_avg, positive=True))
                or (min_avg is not None and not s.number(min_avg, minimum=0))
                or (max_peak is not None and not s.number(max_peak, positive=True))
                or (min_avg is not None and max_avg is not None and min_avg > max_avg)):
            raise s.SamplingError('invalid_input')
        phase_names.add(ph['name'])
        norm_phases.append(dict(ph))
    beat_frames = set()
    norm_beats = []
    for bt in beats:
        if s.number(bt):
            frame, name, max_delta = bt, None, None
        elif (type(bt) is dict and 'frame' in bt
              and set(bt) <= {'frame', 'name', 'max_speed_change'}
              and s.number(bt['frame'])):
            frame = bt['frame']
            name = bt.get('name')
            max_delta = bt.get('max_speed_change')
            if ((name is not None and (type(name) is not str or not 1 <= len(name) <= 128))
                    or (max_delta is not None and not s.number(max_delta, minimum=0))):
                raise s.SamplingError('invalid_input')
        else:
            raise s.SamplingError('invalid_input')
        if frame in beat_frames:
            raise s.SamplingError('invalid_input')
        beat_frames.add(frame)
        norm_beats.append(dict(frame=frame, name=name, max_speed_change=max_delta))
    return norm_phases, norm_beats


def shot_check(camera, subjects, *, frames, cuts=(), phases=(), beats=(),
               measure_subject_framing=False,
               max_phase_avg_speed=None, max_phase_peak_speed=None,
               max_projected_size_rate=None,
               allow_evaluation=False, margin=0.05, max_speed=None,
               max_angular_speed=None, budget_s=2.0):
    result = _envelope()
    result['tool'] = 'shot_check'
    result['truncated']['narrow_by'] = ['subjects', 'frames']
    rows, reasons = [], set()

    def row(code, verdict, subject, observed, expected=None, reason='requested_samples_only'):
        rows.append(dict(code=code, verdict=verdict, subject=subject, observed=observed,
                         expected=expected, reason=reason))

    try:
        if allow_evaluation is not True:
            raise s.SamplingError('evaluation_not_authorized')
        frames = s.validate(subjects, frames, (), None, max_speed, max_angular_speed, 0, budget_s)
        if (not s.number(margin, minimum=0) or margin >= 0.5
                or type(cuts) not in (list, tuple) or len(cuts) > 32
                or any(not s.number(c) or int(c) != c for c in cuts)
                or len(set(cuts)) != len(cuts)):
            raise s.SamplingError('invalid_input')
        norm_phases, norm_beats = _validate_pacing(
            phases, beats, measure_subject_framing,
            max_phase_avg_speed, max_phase_peak_speed, max_projected_size_rate,
        )
        pacing_active = bool(
            norm_phases or norm_beats or measure_subject_framing
            or max_phase_avg_speed is not None or max_phase_peak_speed is not None
            or max_projected_size_rate is not None
        )
        if threading.current_thread() is not threading.main_thread():
            raise s.SamplingError('main_thread_required')
        import bpy
        if not is_supported_blender(bpy.app.version):
            raise s.SamplingError('unsupported_blender')
        from bpy_extras.object_utils import world_to_camera_view
        from mathutils import Vector
        result['blender_version'] = bpy.app.version_string
        scene, view, prepared = s.prepare(bpy, subjects, frames)
        if not isinstance(camera, bpy.types.Object) or camera.type != 'CAMERA':
            raise s.SamplingError('invalid_camera')
        _, _, cam = s.prepare(bpy, [dict(object=camera, bone=None, point='origin', local=None)], frames)
        cam = cam[0]
        camera_data_uid = camera.data.session_uid
        if any(c < scene.frame_start or c > scene.frame_end for c in cuts):
            raise s.SamplingError('invalid_input')
        if any(ph['start'] < scene.frame_start or ph['end'] > scene.frame_end for ph in norm_phases):
            raise s.SamplingError('invalid_input')
        if any(bt['frame'] < scene.frame_start or bt['frame'] > scene.frame_end for bt in norm_beats):
            raise s.SamplingError('invalid_input')
        spf = scene.render.fps_base / scene.render.fps
        checks_run = ['projection', 'camera_motion', 'cuts']
        if pacing_active:
            result['truncated']['narrow_by'] = ['subjects', 'frames', 'phases', 'beats']
            if norm_phases:
                checks_run.append('phases')
            if norm_beats:
                checks_run.append('beats')
            checks_run.append('subject_framing')
        result['checks_run'] = checks_run
        result['data'].update(
            time=dict(range=[scene.frame_start, scene.frame_end], frame=scene.frame_current,
                      subframe=scene.frame_subframe, fps=scene.render.fps, fps_base=scene.render.fps_base,
                      seconds_per_frame=spf),
            units=dict(distance='world BU', speed='BU/s', angle='radians', angular_speed='rad/s',
                       projected_size='normalized_frame', projected_size_rate='screen_fraction/s',
                       system=scene.unit_settings.system, scale_length=scene.unit_settings.scale_length),
            coverage='declared_points_only; no_between_sample_guarantee', occlusion='not_checked',
            camera=cam['subject'], requested_samples=len(frames), completed_samples=0,
        )

        def read(bpy, scene, view, graph, values):
            obj = s._live(scene, view, cam)
            if obj.type != 'CAMERA' or obj.data.session_uid != camera_data_uid:
                raise s.SamplingError('identity_changed')
            ev = obj.evaluated_get(graph)
            matrix = ev.matrix_world
            cam_pos = tuple(float(x) for x in matrix.translation)
            q = s.rotation(matrix)
            lengths = [matrix.col[i].xyz.length for i in range(3)]
            unsupported = (
                cam['unsupported'] or s._unsupported(obj)
                or ('unsupported_projection' if ev.data.type not in ('PERSP', 'ORTHO')
                    or scene.render.use_border or getattr(scene.render, 'use_multiview', False) else None)
                or ('camera_transform_ambiguous' if q is None or any(abs(x - 1) > 1e-5 for x in lengths) else None)
            )
            points = []
            distances = []
            projected_bounds = []
            for idx, (position, _, reason) in enumerate(values):
                if unsupported or position is None:
                    points.append(None)
                    if pacing_active:
                        distances.append(None)
                        projected_bounds.append((None, unsupported or reason or 'subject_unavailable'))
                    continue
                v = world_to_camera_view(scene, ev, Vector(position))
                numbers = [float(v.x), float(v.y), float(v.z), float(ev.data.clip_start), float(ev.data.clip_end)]
                if not all(s.number(n) for n in numbers):
                    points.append(None)
                    if pacing_active:
                        distances.append(None)
                        projected_bounds.append((None, 'nonfinite_projection'))
                    continue
                observation = m.point_result(*numbers, margin)
                subject_obj = s._live(scene, view, prepared[idx])
                observation['hide_viewport'] = subject_obj.hide_viewport
                observation['hide_render'] = subject_obj.hide_render
                points.append(observation)
                if pacing_active:
                    try:
                        dist = math.dist(cam_pos, position)
                    except OverflowError:
                        dist = None
                    distances.append(dist if s.number(dist) else None)
                    if prepared[idx]['bone'] is not None:
                        projected_bounds.append((None, 'bone_probe_no_bounds'))
                    elif subject_obj.type != 'MESH':
                        projected_bounds.append((None, 'non_mesh_subject'))
                    else:
                        subj_ev = subject_obj.evaluated_get(graph)
                        if subj_ev.data is None or len(subj_ev.data.vertices) == 0:
                            projected_bounds.append((None, 'empty_mesh'))
                        else:
                            corners = [
                                world_to_camera_view(scene, ev, subj_ev.matrix_world @ Vector(c))
                                for c in subj_ev.bound_box
                            ]
                            proj_res, proj_err = m.projected_bounds_result(
                                [(float(c.x), float(c.y), float(c.z)) for c in corners],
                                float(ev.data.clip_start),
                                float(ev.data.clip_end),
                                is_persp=(ev.data.type == 'PERSP'),
                            )
                            projected_bounds.append((proj_res, proj_err))
            return dict(
                position=cam_pos, rotation=q, points=points,
                distances=distances, projected_bounds=projected_bounds,
                reason=unsupported, hide_viewport=obj.hide_viewport, hide_render=obj.hide_render,
            )

        samples, state, sample_reasons, error = s.sample(bpy, scene, view, prepared, frames, budget_s, read)
        result['data'].update(sampling=state, completed_samples=len(samples))
        reasons.update(sample_reasons)
        if error:
            result.update(ok=False, error=dict(type=error))

        all_intervals = []
        for (f0, a), (f1, b) in zip(samples, samples[1:]):
            ca, cb = a[-1], b[-1]
            dt = (f1 - f0) * spf
            crossed = m.crosses_cut(f0, f1, cuts)
            valid_cam = not (ca['reason'] or cb['reason']) and dt > 0
            try:
                dist = math.dist(ca['position'], cb['position']) if valid_cam else None
            except OverflowError:
                dist = None
            speed = (dist / dt) if (dist is not None and s.number(dist)) else None
            if speed is not None and not s.number(speed):
                speed = None
            angle = s.angle(ca['rotation'], cb['rotation']) if valid_cam else None
            omega = (angle / dt) if (angle is not None and s.number(angle)) else None
            if omega is not None and not s.number(omega):
                omega = None
            all_intervals.append(dict(
                f0=f0, f1=f1, dt=dt, crossed_cut=crossed,
                distance=dist, speed=speed, angle=angle, angular_speed=omega,
            ))

        sampled_frames = [f for f, _ in samples]
        for frame, values in samples:
            camera_sample = values[-1]
            if camera_sample['reason']:
                reasons.add(camera_sample['reason'])

        if pacing_active:
            for ph in norm_phases:
                obs, exp, verdict, reason, complete = m.phase_pacing(
                    ph, all_intervals, sampled_frames, frames,
                    default_max_avg=max_phase_avg_speed, default_max_peak=max_phase_peak_speed,
                )
                if not complete:
                    reasons.add('phase_coverage_limited')
                if obs['avg_speed'] is None:
                    reasons.add('unmeasurable_velocity')
                row('PHASE_PACING', verdict, dict(phase=s.text(ph['name'])), obs, exp, reason)

            for bt in norm_beats:
                obs, exp, verdict, reason, complete = m.beat_pacing(bt, all_intervals, sampled_frames)
                if not complete:
                    reasons.add(reason)
                beat_subj = dict(frame=bt['frame'])
                if bt['name'] is not None:
                    beat_subj['beat'] = s.text(bt['name'])
                row('BEAT_PACING', verdict, beat_subj, obs, exp, reason)

            for i, p in enumerate(prepared):
                subj_ident = dict(probe=i, uid=p['subject']['uid'], name=p['subject']['name'])
                dist_pts = []
                cov_pts = []
                size_pts = []
                unavail_frames = []
                unavail_reasons = set()
                for frame, values in samples:
                    cs = values[-1]
                    d = cs['distances'][i] if i < len(cs['distances']) else None
                    if d is not None and s.number(d):
                        dist_pts.append((frame, d))
                    pb, perr = cs['projected_bounds'][i] if i < len(cs['projected_bounds']) else (None, 'unavailable')
                    if pb is not None:
                        cov_pts.append((frame, pb['screen_coverage']))
                        size_pts.append((frame, pb['projected_size']))
                    else:
                        unavail_frames.append(frame)
                        if perr:
                            unavail_reasons.add(perr)
                if unavail_frames:
                    reasons.add('projected_size_unavailable')
                min_d = min(dist_pts, key=lambda x: x[1]) if dist_pts else None
                max_d = max(dist_pts, key=lambda x: x[1]) if dist_pts else None
                min_cov = min(cov_pts, key=lambda x: x[1]) if cov_pts else None
                max_cov = max(cov_pts, key=lambda x: x[1]) if cov_pts else None
                min_sz = min(size_pts, key=lambda x: x[1]) if size_pts else None
                max_sz = max(size_pts, key=lambda x: x[1]) if size_pts else None

                size_rates = []
                cov_rates = []
                rate_cuts_excluded = 0
                for (f0, a), (f1, b) in zip(samples, samples[1:]):
                    if m.crosses_cut(f0, f1, cuts):
                        rate_cuts_excluded += 1
                        continue
                    dt = (f1 - f0) * spf
                    pb0, _ = a[-1]['projected_bounds'][i]
                    pb1, _ = b[-1]['projected_bounds'][i]
                    if pb0 is not None and pb1 is not None and dt > 0:
                        sr = (pb1['projected_size'] - pb0['projected_size']) / dt
                        cr = (pb1['screen_coverage'] - pb0['screen_coverage']) / dt
                        if s.number(sr) and s.number(cr):
                            size_rates.append((sr, [f0, f1]))
                            cov_rates.append((cr, [f0, f1]))
                peak_sr = max(size_rates, key=lambda x: abs(x[0])) if size_rates else None
                peak_cr = max(cov_rates, key=lambda x: abs(x[0])) if cov_rates else None
                rate_complete = (
                    len(samples) == len(frames) and not unavail_frames
                    and (len(size_rates) + rate_cuts_excluded) == max(0, len(samples) - 1)
                    and bool(size_rates)
                )
                if max_projected_size_rate is None:
                    rate_verdict = 'UNKNOWN'
                elif peak_sr is not None and abs(peak_sr[0]) > max_projected_size_rate:
                    rate_verdict = 'FAIL'
                elif rate_complete:
                    rate_verdict = 'PASS'
                else:
                    rate_verdict = 'UNKNOWN'

                framing_obs = dict(
                    dist_range=[min_d[1], max_d[1]] if min_d else None,
                    dist_frames=[min_d[0], max_d[0]] if min_d else None,
                    cov_range=[min_cov[1], max_cov[1]] if min_cov else None,
                    size_range=[min_sz[1], max_sz[1]] if min_sz else None,
                    max_size_rate=abs(peak_sr[0]) if peak_sr else None,
                    max_size_rate_frames=peak_sr[1] if peak_sr else None,
                    size_rate_range=[min(x[0] for x in size_rates), max(x[0] for x in size_rates)] if size_rates else None,
                    cov_rate_range=[min(x[0] for x in cov_rates), max(x[0] for x in cov_rates)] if cov_rates else None,
                    cuts_excluded=rate_cuts_excluded,
                    method='evaluated_bound_box_corners',
                )
                if unavail_frames:
                    framing_obs['unavail_frames'] = unavail_frames
                    framing_obs['unavail_reasons'] = sorted(unavail_reasons)
                row('SUBJECT_FRAMING', rate_verdict, subj_ident, framing_obs,
                    dict(max_projected_size_rate=max_projected_size_rate) if max_projected_size_rate is not None else None,
                    'evaluated_bounds_only; occlusion_not_checked' if not unavail_frames else 'incomplete_or_unavailable_bounds')

        if not pacing_active:
            for frame, values in samples:
                camera_sample = values[-1]
                for i, p in enumerate(prepared):
                    obs = camera_sample['points'][i]
                    verdict = 'UNKNOWN' if obs is None else ('PASS' if obs['inside_safe_frame'] and obs['inside_clip'] else 'FAIL')
                    row('POINT_FRAME_CLIP', verdict, dict(probe=i, frame=frame, **p['subject']), obs,
                        dict(margin=margin), 'point_only; occlusion_not_checked')

        intervals = [
            (iv['f0'], iv['f1'], iv['speed'], iv['angular_speed'])
            for iv in all_intervals if not iv['crossed_cut']
        ]
        for cut in sorted(cuts):
            if cut - 1 not in sampled_frames or cut not in sampled_frames:
                reasons.add('cut_coverage_limited')
                row('CUT_COVERAGE', 'UNKNOWN', dict(cut=cut), None, [cut - 1, cut], 'adjacent_integer_frames_required')
        for code, idx, limit in [('CAMERA_SPEED', 2, max_speed), ('CAMERA_ANGULAR_SPEED', 3, max_angular_speed)]:
            valid = [v for v in intervals if v[idx] is not None and s.number(v[idx])]
            peak = max(valid, key=lambda v: v[idx]) if valid else None
            complete = len(samples) == len(frames) and len(valid) == len(intervals) and bool(intervals)
            verdict = ('UNKNOWN' if limit is None or not peak else 'FAIL' if peak[idx] > limit else 'PASS' if complete else 'UNKNOWN')
            row(code, verdict, cam['subject'], None if peak is None else dict(max=peak[idx], frames=peak[:2]), limit,
                'sampled_intervals_only; full_turns_can_alias')

        if pacing_active:
            for frame, values in samples:
                camera_sample = values[-1]
                for i, p in enumerate(prepared):
                    obs = camera_sample['points'][i]
                    verdict = 'UNKNOWN' if obs is None else ('PASS' if obs['inside_safe_frame'] and obs['inside_clip'] else 'FAIL')
                    if obs is not None:
                        obs = dict(obs)
                        obs['distance'] = camera_sample['distances'][i] if i < len(camera_sample['distances']) else None
                        pb, _ = camera_sample['projected_bounds'][i] if i < len(camera_sample['projected_bounds']) else (None, None)
                        obs['screen_coverage'] = None if pb is None else pb['screen_coverage']
                    row('POINT_FRAME_CLIP', verdict, dict(probe=i, frame=frame, **p['subject']), obs,
                        dict(margin=margin), 'point_only; occlusion_not_checked')

        if samples:
            result['data']['camera_hide'] = dict(viewport=samples[0][1][-1]['hide_viewport'], render=samples[0][1][-1]['hide_render'])
    except s.SamplingError as exc:
        reasons.add(exc.args[0]); result.update(ok=False, error=dict(type=exc.args[0]))
    except ImportError:
        reasons.add('blender_unavailable'); result.update(ok=False, error=dict(type='blender_unavailable'))
    except Exception:
        reasons.add('backend_error'); result.update(ok=False, error=dict(type='backend_error'))
    return _finish(result, rows, reasons)
