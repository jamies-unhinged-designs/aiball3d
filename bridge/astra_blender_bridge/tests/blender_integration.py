# SPDX-License-Identifier: GPL-3.0-or-later
"""Run inside existing Blender: exec(compile(open(path).read(), path, 'exec')).

Loads candidate API from the workspace without upgrading the installed add-on.
Uses temporary test data, a disposable add-on, and mocked permission values.
Never changes the user's bridge permission switches or saves their .blend.
"""
import importlib.util
import json
from pathlib import Path
import sys
import traceback
import uuid
from unittest.mock import patch

import bpy
import addon_utils

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("astra_candidate_api", ROOT / "addon/astra_blender_bridge/api.py")
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)
results = []
test_name = "Astra Integration " + uuid.uuid4().hex[:8]
original_selection = list(bpy.context.selected_objects)
original_active = bpy.context.view_layer.objects.active
created, mesh, mat, col = None, None, None, None
fixture = "astra_test_fixture"
sys.path.insert(0, str(ROOT / "tests"))
grant = {"inspect": True, **{k: False for k in api.PERMISSIONS}}


def check(name, test):
    try:
        test()
        results.append({"test": name, "passed": True})
    except Exception:
        results.append({"test": name, "passed": False, "traceback": traceback.format_exc()})


def expect_error(fn, cls=PermissionError):
    try:
        fn()
    except cls:
        return
    raise AssertionError("Expected " + cls.__name__)


def expect(condition, message="Assertion failed"):
    if not condition:
        raise AssertionError(message)


try:
    with patch.object(api, "permissions", lambda: dict(grant)):
        check("scene inspection", lambda: expect(api.inspect({"kind": "scene"})['scene'] == bpy.context.scene.name))
        check("edit locked", lambda: expect_error(lambda: api.edit({"action": "create_cube"})))
        check("python locked", lambda: expect_error(lambda: api.develop({"action": "python", "code": "result = 1"})))
        grant['edit_scene'] = True
        info = api.edit({"action": "create_cube", "name": test_name, "collection": test_name})['object']
        created = bpy.data.objects[info['name']]
        mesh = created.data
        col = bpy.data.collections[test_name]
        check("cube readback", lambda: expect(api.inspect({"kind":"object", "name":created.name})['mesh']['vertices'] == 8))
        for obj in original_selection:
            obj.select_set(False)
        created.select_set(True)
        bpy.context.view_layer.objects.active = created
        check("live selection", lambda: expect(api.inspect({"kind":"selection"})['active_object']['uid'] == info['uid']))
        check("stale uid rejected", lambda: expect_error(lambda: api.edit({"action":"transform", "name":created.name, "uid":"stale"}), ValueError))
        moved = api.edit({"action":"transform", "name":created.name, "uid":info['uid'], "location":[3,4,5], "scale":[2,1,1]})
        check("transform readback", lambda: expect(moved['object']['location'] == [3,4,5] and moved['object']['dimensions'] == [4,2,2]))
        check("delete separately locked", lambda: expect_error(lambda: api.edit({"action":"delete_object", "name":created.name, "uid":info['uid']})))
        modifier = created.modifiers.new("Test Bevel", 'BEVEL')
        modifier.width = 0.125
        check("modifier values", lambda: expect(abs(api.inspect({"kind":"modifiers", "name":created.name})['items'][0]['properties']['width'] - 0.125) < 1e-6))
        mat = bpy.data.materials.new(test_name)
        mat.use_nodes = True
        created.data.materials.append(mat)
        check("material inspection", lambda: expect(api.inspect({"kind":"materials", "name":mat.name})['node_count'] >= 2))
        check("shader inspection", lambda: expect(any(n['type'] == 'ShaderNodeBsdfPrincipled' for n in api.inspect({"kind":"nodes", "name":mat.name})['items'])))
        check("shader links", lambda: expect(api.inspect({"kind":"links", "name":mat.name})['total'] >= 1))
        check("collection members", lambda: expect(api.inspect({"kind":"collections", "name":col.name})['objects']['total'] == 1))
        check("pagination", lambda: expect(api.inspect({"kind":"scene", "limit":1})['objects']['next_offset'] == 1))
        for key in api.PERMISSIONS:
            grant.update({k: True for k in api.PERMISSIONS})
            grant[key] = False
            check("development requires " + key, lambda: expect_error(lambda: api.develop({"action":"python", "code":"result = 1"})))
        grant.update({k: True for k in api.PERMISSIONS})
        check("python result", lambda: expect(api.develop({"action":"python", "code":"result = {'version': bpy.app.version_string}"})['result']['version'] == bpy.app.version_string))
        error = api.develop({"action":"python", "code":"raise ValueError('intentional fixture exception')"})
        check("Python traceback", lambda: expect(not error['ok'] and 'ValueError' in error['error']['traceback']))
        check("bounded output", lambda: expect(len(api.develop({"action":"python", "code":"print('x'*20000)"})['output']) < 6100))
        addon_utils.enable(fixture, default_set=True)
        check("enabled add-on metadata", lambda: expect(api.inspect({"kind":"addons", "name":fixture})['enabled']))
        check("operator metadata", lambda: expect(api.inspect({"kind":"operator", "name":"astra_fixture.check"})['operator'] == 'astra_fixture.check'))
        check("operator execution", lambda: expect(api.develop({"action":"operator", "operator":"astra_fixture.check"})['ok']))
        check("add-on reload", lambda: expect(api.develop({"action":"reload_addon", "module":fixture})['ok']))
        bpy.app.driver_namespace['astra_fixture_fail_registration'] = True
        error = api.develop({"action":"reload_addon", "module":fixture})
        check("registration error returned", lambda: expect(not error['ok'] and 'Intentional Astra fixture' in error['error']['traceback']))
        check("invalid operator error", lambda: expect(not api.develop({"action":"operator", "operator":"astra_fixture.missing"})['ok']))
        deleted = api.edit({"action":"delete_object", "name":created.name, "uid":info['uid']})
        created = None
        check("delete verified", lambda: expect(deleted['verified_absent']))
except Exception:
    results.append({"test":"test harness", "passed":False, "traceback":traceback.format_exc()})
finally:
    bpy.app.driver_namespace.pop('astra_fixture_fail_registration', None)
    addon_utils.disable(fixture, default_set=True)
    sys.path.remove(str(ROOT / "tests"))
    if created:
        bpy.data.objects.remove(created, do_unlink=True)
    if mesh:
        bpy.data.meshes.remove(mesh)
    if mat:
        bpy.data.materials.remove(mat)
    if col:
        bpy.data.collections.remove(col)
    for obj in original_selection:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = original_active
    bpy.context.view_layer.update()
    out = ROOT / 'outputs'
    out.mkdir(exist_ok=True)
    (out / 'integration.json').write_text(json.dumps(results, indent=2), encoding='utf-8')
    print('ASTRA TESTS:', sum(r['passed'] for r in results), '/', len(results))
