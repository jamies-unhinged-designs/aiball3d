# SPDX-License-Identifier: GPL-3.0-or-later
"""Disposable synthetic source-process tests; never run in an owner session."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
import bpy
from aiball3d.isolated_capture import CaptureError, capture_orthographic
from tests.blender_spatial_adapter import cube
from tests.blender_view_capture_spike import source_state
from tests.test_isolated_capture import VERTICES, FACES


class SourceIsolationTests(unittest.TestCase):
    def setUp(self):
        from aiball3d._compat import is_supported_runtime
        self.assertTrue(is_supported_runtime(bpy.app.version, sys.version_info))
        self.assertTrue(bpy.app.background)
        self.assertFalse(bpy.data.filepath)
        self.scratch = tempfile.TemporaryDirectory(dir='/tmp')
        self.addCleanup(self.scratch.cleanup)
        self.root = Path(self.scratch.name)
        self.obj = cube('T3 source synthetic')
        self.addCleanup(bpy.data.objects.remove, self.obj, do_unlink=True)
        bpy.context.scene.render.engine='CYCLES'
        bpy.context.view_layer.update()
        self.obj.location.x = 2  # pending transform must not be refreshed
        self.events=[]
        def callback(*args): self.events.append('called')
        self.callback=callback
        for name in ('render_pre', 'depsgraph_update_pre', 'depsgraph_update_post'):
            getattr(bpy.app.handlers,name).append(callback)
            self.addCleanup(getattr(bpy.app.handlers,name).remove,callback)
        self.kw=dict(coordinate_system='WORLD_BU', python_executable=sys.executable,
                     temp_dir=self.root, view='top', centre=(0,0,0), span_x=4,width=64,height=64)

    def test_direct_live_process_call_is_rejected_without_mutation(self):
        before=source_state()
        with self.assertRaises(CaptureError) as cm:
            with capture_orthographic(VERTICES,FACES,**self.kw): self.fail('live caller')
        self.assertEqual(cm.exception.code,'invalid_runtime')
        self.assertEqual(source_state(),before)
        self.assertEqual(self.events,[])
        self.assertEqual(list(self.root.iterdir()),[])

    def test_external_client_success_and_failure_preserve_source(self):
        # Test fixture explicitly starts a standalone client, not a toolkit/Bridge
        # entry point. The source process shares no bpy state with that client.
        file=self.root/'source.blend'
        bpy.ops.wm.save_as_mainfile(filepath=str(file))
        before_bytes=hashlib.sha256(file.read_bytes()).hexdigest()
        self.obj.location.x=3
        self.events.clear()
        before=source_state()
        for target in ('test_landscape','test_real_blender_timeout_cleanup'):
            proc=subprocess.run([sys.executable,'-B',str(REPO/'tests/isolated_capture_integration.py'),
                                 'IsolatedCaptureIntegration.'+target], cwd=self.root,
                                capture_output=True,timeout=60,check=False,
                                env=os.environ | {'AIBALL_TEST_PYTHON':sys.executable})
            self.assertEqual(proc.returncode,0,proc.stderr.decode()[-2000:])
            self.assertEqual(source_state(),before)
            self.assertEqual(self.events,[])
            self.assertEqual(hashlib.sha256(file.read_bytes()).hexdigest(),before_bytes)
            self.assertEqual(list(self.root.iterdir()),[file])
        print('T3_SOURCE unchanged_scene=true pending_transform=true callbacks=0 saved_bytes_equal=true',flush=True)


if __name__ == '__main__': unittest.main(verbosity=2)
