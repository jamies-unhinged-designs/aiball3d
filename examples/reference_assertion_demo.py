# SPDX-License-Identifier: GPL-3.0-or-later
"""Guard a small build, then check actual base-mesh geometry against a v1 spec.

Run from the repository root in disposable Blender 5.2 LTS or 5.3 / Python 3.13:
    python -B -m examples.reference_assertion_demo
The example removes only the temporary mesh and object it creates. The printed
reports demonstrate PASS, FAIL and UNKNOWN; see S7 for adapting the pattern.
"""
import json
import sys

import bpy

from aiball3d.mesh_audit import mesh_audit
from aiball3d.run_guard import guard
from aiball3d.scene_digest import scene_digest
from aiball3d.reference_assertions import assert_reference, summarize_reference_verification
from aiball3d.reference_measurement import build_spec


def tag(obj):
    """Record the immediate caller; tags are unverified provenance claims."""
    caller = sys._getframe(1)
    try:
        obj['aiball3d_source_script'] = 'examples/reference_assertion_demo.py'
        obj['aiball3d_source_function'] = caller.f_code.co_qualname
        obj['aiball3d_source_line'] = caller.f_lineno
    finally:
        del caller
    return obj


def check_base_mesh(spec, objects, *, origin_world_bu, tolerance, landmarks=None, features=None):
    """Example policy: refuse geometry that needs evaluated mesh inspection.

    The underlying helper measures base vertices even when modifiers exist. This
    example instead refuses modifiers and shape keys, so its result cannot be
    mistaken for a check of their evaluated output. The caller must include all
    intended meshes, establish axis/origin semantics and map landmark vertices.
    """
    if any(obj.modifiers or obj.data.shape_keys for obj in objects if obj.type == 'MESH'):
        raise ValueError('example only checks meshes without modifiers or shape keys')
    return assert_reference(spec, objects, origin_world_bu=origin_world_bu,
                            tolerance=tolerance, landmarks=landmarks, features=features)


def _make_box_mesh(name, x0, x1, y0_canon, y1_canon, z0, z1):
    """Create a watertight 8-vertex box in Blender world coordinates from canonical bounds."""
    by0, by1 = -y1_canon, -y0_canon
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(
        [(x0, by0, z0), (x1, by0, z0), (x1, by1, z0), (x0, by1, z0),
         (x0, by0, z1), (x1, by0, z1), (x1, by1, z1), (x0, by1, z1)],
        [],
        [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
         (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)],
    )
    mesh.update()
    return mesh


def demonstration():
    """Build one temporary prop and compare it before and after an X distortion."""
    observations = {
        'schema': 'aiball3d.reference_observations', 'version': 1,
        'object_class': 'prop',
        'reference': {'id': 'synthetic-demo', 'layout': 'synthetic orthographic dimensions'},
        'views': [{'id': 'profile', 'kind': 'PROFILE', 'projection': 'orthographic',
                   'location': 'synthetic', 'orientation': '+X front, +Z up',
                   'length_source': 100, 'evidence': ['synthetic length endpoints']}],
        'owner_length_m': {'value': 1.2, 'evidence': ['synthetic owner length']},
        'tolerance': {'absolute_normalized': 1, 'relative': 0},
        'observations': [
            {'id': 'length', 'target': 'overall.length', 'value': 100,
             'unit': 'source', 'view': 'profile', 'status': 'observed',
             'confidence': 1, 'evidence': ['synthetic overall length']},
            {'id': 'unknown', 'target': 'landmarks.tip.z', 'value': None,
             'unit': 'normalized', 'view': None, 'status': 'unresolved',
             'confidence': 0, 'evidence': ['landmark not identified']},
            {'id': 'detail', 'target': 'features.part.width', 'value': 20,
             'unit': 'normalized', 'view': None, 'status': 'observed',
             'confidence': 1, 'evidence': ['synthetic feature; no mesh mapping']},
        ],
    }
    spec = build_spec(observations)
    origin = (2.0, -1.0, 1.0)  # canonical origin in world Blender units
    scale = bpy.context.scene.unit_settings.scale_length  # metres per Blender unit
    if scale <= 0:
        raise ValueError('a positive scene unit scale is required')
    length = spec['measurements']['overall.length']['value'] * spec['physical_scale']['metres_per_normalized_unit'] / scale
    # Cross-section is illustrative; no reference width or height is claimed.
    section = length / 5
    mesh = obj = None
    try:
        with guard('reference assertion example', checkpoint='none') as g:
            mesh = bpy.data.meshes.new('AIBall3D_ReferenceExampleMesh')
            mesh.from_pydata([(0, 0, 0), (length, 0, 0), (length, -section, 0), (0, -section, 0),
                              (0, 0, section), (length, 0, section),
                              (length, -section, section), (0, -section, section)], [],
                             [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
                              (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)])
            mesh.update()
            obj = tag(bpy.data.objects.new('AIBall3D_ReferenceExample', mesh))
            bpy.context.collection.objects.link(obj)
            obj.location = origin
        build_report = json.loads(g.report())
        if not build_report['ok'] or not build_report['observation_complete'] or not build_report['truncated']['output_complete']:
            raise RuntimeError('guard could not fully report the build')
        bpy.context.view_layer.update()
        tolerance = {'absolute_normalized': 0.05, 'relative': 0}
        good = check_base_mesh(spec, [obj], origin_world_bu=origin, tolerance=tolerance)
        obj.scale.x = 1.25  # deliberate geometry error; spec and tolerance unchanged
        wrong = check_base_mesh(spec, [obj], origin_world_bu=origin, tolerance=tolerance)
        return {'build_guard': build_report, 'matching': good, 'altered': wrong}
    finally:
        if obj is not None:
            bpy.data.objects.remove(obj, do_unlink=True)
        if mesh is not None and mesh.users == 0:
            bpy.data.meshes.remove(mesh)


def s2_orthographic_demonstration():
    """Demonstrate S2 multi-view reconstruction, target semantics and hidden topology."""
    observations = {
        'schema': 'aiball3d.reference_observations',
        'version': 1,
        'object_class': 'vehicle',
        'reference': {'id': 'synthetic-s2-cart', 'layout': 'profile top-left, plan bottom-left, front top-right'},
        'views': [
            {'id': 'profile', 'kind': 'PROFILE', 'projection': 'orthographic',
             'location': 'top-left', 'orientation': 'right +X, up +Z',
             'length_source': 500, 'evidence': ['rear x=50, front x=550; span 500 px']},
            {'id': 'plan', 'kind': 'PLAN', 'projection': 'orthographic',
             'location': 'bottom-left', 'orientation': 'right +X, down +Y',
             'length_source': 500, 'evidence': ['rear x=50, front x=550; span 500 px']},
            {'id': 'front', 'kind': 'FRONT', 'projection': 'orthographic',
             'location': 'top-right', 'orientation': 'left +Y, up +Z',
             'length_source': 400,
             'evidence': ['shared width 250 px in plan spans 200 px in front; transferred length_source=400 px']},
        ],
        'owner_length_m': {'value': 2.0, 'evidence': ['owner specified 2.0 m cart length']},
        'tolerance': {'absolute_normalized': 5, 'relative': 0.02},
        'target_semantics': {
            'features.cabin.length': {
                'kind': 'span', 'axis': 'X',
                'description': 'Fore-aft cabin length in profile and plan',
                'aliases': ['features.cabin.width'],
                'endpoints': ['landmarks.cabin_rear.x', 'landmarks.cabin_front.x'],
            },
            'landmarks.body_bottom.z': {
                'kind': 'coordinate', 'axis': 'Z',
                'description': 'Underside elevation of the main chassis box',
                'aliases': ['landmarks.underside.z'],
            },
            'features.wheel.width': {
                'kind': 'span', 'axis': 'Y',
                'description': 'Transverse span of a single outer wheel in front view',
                'aliases': ['features.wheel.thickness'],
            },
        },
        'hidden_topology': [
            {
                'id': 'wheel_assembly',
                'feature': 'underbody_wheels',
                'status': 'inferred',
                'targets': ['features.wheel.width'],
                'selected_option': 'four_split_outer_wheels',
                'rationale': 'Front view shows outer wheel treads at |y|=175..250 with open centre underbody',
                'options': [
                    {'id': 'four_split_outer_wheels', 'status': 'inferred', 'confidence': 0.75,
                     'description': 'Four split outer wheels with open centre underbody',
                     'evidence': ['outer wheel faces visible at |y|=175..250 in front view']},
                    {'id': 'full_width_axle_blocks', 'status': 'ambiguous', 'confidence': 0.35,
                     'description': 'Continuous full-width axle blocks across y=-250..250',
                     'evidence': ['profile silhouette alone cannot rule out full-width axle blocks']},
                ],
            }
        ],
        'observations': [
            {'id': 'len_prof', 'target': 'overall.length', 'value': 500,
             'unit': 'source', 'view': 'profile', 'status': 'observed',
             'confidence': 0.95, 'evidence': ['profile length 500 px']},
            {'id': 'wid_plan', 'target': 'overall.width', 'value': 250,
             'unit': 'source', 'view': 'plan', 'status': 'observed',
             'confidence': 0.95, 'evidence': ['plan outer width 250 px']},
            {'id': 'wid_front', 'target': 'overall.width', 'value': 200,
             'unit': 'source', 'view': 'front', 'status': 'observed',
             'confidence': 0.9, 'evidence': ['front outer width 200 px']},
            {'id': 'hgt_prof', 'target': 'overall.height', 'value': 200,
             'unit': 'source', 'view': 'profile', 'status': 'observed',
             'confidence': 0.95, 'evidence': ['ground z=0 to cabin roof z=200 px']},
            {'id': 'body_bot', 'target': 'landmarks.body_bottom.z', 'value': 50,
             'unit': 'source', 'view': 'profile', 'status': 'observed',
             'confidence': 0.9, 'evidence': ['chassis underside at 50 px above ground']},
            {'id': 'cab_rear', 'target': 'landmarks.cabin_rear.x', 'value': 150,
             'unit': 'source', 'view': 'profile', 'status': 'observed',
             'confidence': 0.9, 'evidence': ['cabin rear wall at x=150 px']},
            {'id': 'cab_front', 'target': 'landmarks.cabin_front.x', 'value': 350,
             'unit': 'source', 'view': 'profile', 'status': 'observed',
             'confidence': 0.9, 'evidence': ['cabin front wall at x=350 px']},
            {'id': 'cab_len', 'target': 'features.cabin.length', 'value': 200,
             'unit': 'source', 'view': 'profile', 'status': 'observed',
             'confidence': 0.9, 'evidence': ['cabin span 350 - 150 = 200 px']},
            {'id': 'wheel_w', 'target': 'features.wheel.width', 'value': 30,
             'unit': 'source', 'view': 'front', 'status': 'inferred',
             'confidence': 0.75, 'evidence': ['single wheel tread width 30 px in front view']},
        ],
    }
    spec = build_spec(observations)
    scale = bpy.context.scene.unit_settings.scale_length
    factor = spec['physical_scale']['metres_per_normalized_unit'] / scale
    m = {k: v['value'] * factor for k, v in spec['measurements'].items() if v['value'] is not None}
    half_w = m['overall.width'] / 2.0
    wheel_w = m['features.wheel.width']
    created_objects = []
    created_meshes = []
    try:
        with guard('s2 orthographic demo', checkpoint='none') as g:
            chassis_m = _make_box_mesh(
                'S2Demo_ChassisMesh', 0.0, m['overall.length'],
                -(half_w - wheel_w), half_w - wheel_w,
                m['landmarks.body_bottom.z'], 0.6 * m['overall.height'],
            )
            created_meshes.append(chassis_m)
            chassis = tag(bpy.data.objects.new('S2Demo_Chassis', chassis_m))
            bpy.context.collection.objects.link(chassis)
            created_objects.append(chassis)

            cabin_m = _make_box_mesh(
                'S2Demo_CabinMesh', m['landmarks.cabin_rear.x'], m['landmarks.cabin_front.x'],
                -(half_w - wheel_w), half_w - wheel_w,
                0.6 * m['overall.height'], m['overall.height'],
            )
            created_meshes.append(cabin_m)
            cabin = tag(bpy.data.objects.new('S2Demo_Cabin', cabin_m))
            bpy.context.collection.objects.link(cabin)
            created_objects.append(cabin)

            for label, x0, x1 in (('Rear', 0.1 * m['overall.length'], 0.3 * m['overall.length']),
                                  ('Front', 0.7 * m['overall.length'], 0.9 * m['overall.length'])):
                for side, y0, y1 in (('L', -half_w, -(half_w - wheel_w)),
                                     ('R', half_w - wheel_w, half_w)):
                    wm = _make_box_mesh(f'S2Demo_Wheel_{label}_{side}Mesh',
                                        x0, x1, y0, y1, 0.0, 0.25 * m['overall.height'])
                    created_meshes.append(wm)
                    wo = tag(bpy.data.objects.new(f'S2Demo_Wheel_{label}_{side}', wm))
                    bpy.context.collection.objects.link(wo)
                    created_objects.append(wo)
        guard_report = json.loads(g.report())
        bpy.context.view_layer.update()
        assertions = check_base_mesh(
            spec, created_objects, origin_world_bu=(0.0, 0.0, 0.0),
            tolerance={'absolute_normalized': 2.0, 'relative': 0.01},
            landmarks={
                'landmarks.underside.z': {'object': chassis, 'bound': 'min'},
                'landmarks.cabin_rear.x': {'object': cabin, 'bound': 'min'},
                'landmarks.cabin_front.x': {'object': cabin, 'bound': 'max'},
            },
            features={
                'features.cabin.width': {'object': cabin, 'axis': 'X'},
                'features.wheel.width': {'object': created_objects[-1], 'axis': 'Y'},
            },
        )
        summary = summarize_reference_verification(spec, assertions, include_aliases=True)
        audit = json.loads(mesh_audit(
            created_objects, evaluated=False,
            checks=('counts', 'topology', 'orientation', 'interpenetration'),
            allow_boundary=False,
        ))
        digest = json.loads(scene_digest(root='S2Demo_Cabin', depth=0, fields=('name', 'source')))
        return {
            'build_guard': guard_report,
            'assertions': assertions,
            'summary': summary,
            'mesh_audit_ok': audit['ok'],
            'mesh_audit_status': audit['summary']['status'],
            'digest_ok': digest['ok'],
        }
    finally:
        for obj in created_objects:
            bpy.data.objects.remove(obj, do_unlink=True)
        for mesh in created_meshes:
            if mesh.users == 0:
                bpy.data.meshes.remove(mesh)


if __name__ == '__main__':
    print(json.dumps(demonstration(), indent=2, sort_keys=True, allow_nan=False))
