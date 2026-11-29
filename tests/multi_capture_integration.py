# SPDX-License-Identifier: GPL-3.0-or-later
"""Standalone isolated renderer test for multi-object packets."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aiball3d.capture_packet import dumps
from aiball3d.view_capture import view_capture
from aiball3d.isolated_capture import CaptureError, _decode_png
from tests.test_multi_capture import fixture

class MultiIntegration(unittest.TestCase):
    def test_mixed_masks_persistent_and_failures(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as temp:
            root=Path(temp); scratch=root/'scratch'; scratch.mkdir(); out=root/'out'; out.mkdir()
            data=dumps(fixture())
            kw=dict(python_executable=os.environ['AIBALL_TEST_PYTHON'], temp_dir=scratch, size=64)
            with view_capture(data, **kw, views=('top','persp'), sheet=True, silhouette=True,
                              centre=(1.5,0,0), span_x=8, out_dir=out) as result:
                self.assertEqual(len(result.sources),2)
                self.assertEqual(result.sources[1]['vertex_range'],(8,16))
                top=result.views[0][1]
                self.assertEqual(top.calibration.world_to_pixel((0,0,0)),(20,32))
                self.assertEqual(top.calibration.world_to_pixel((3,0,0)),(44,32))
                pixels=_decode_png(result.silhouette_paths[0][1].read_bytes(),64,64)
                self.assertEqual(sum(row[x*4] == 255 for row in pixels for x in range(64)), 512)
                paths=[c.png_path for _,c in result.views]+[p for _,p in result.silhouette_paths]+[result.contact_sheet_path]
            self.assertTrue(all(p.exists() for p in paths)); self.assertEqual(list(scratch.iterdir()),[])
            for override,code in (({'python_executable':'/bin/false'},'worker_failed'),({'timeout_s':.1},'worker_timeout')):
                with self.assertRaises(CaptureError) as error:
                    with view_capture(data, **(kw|override), views=('top',)): pass
                self.assertEqual(error.exception.code,code); self.assertEqual(list(scratch.iterdir()),[])
            with view_capture(data, **kw, views=('top',)) as result:
                temporary = result.views[0][1].png_path
                self.assertTrue(temporary.exists())
                self.assertEqual(len(result.sources), 2)
            self.assertFalse(temporary.exists())
            with view_capture(data, **kw, views=('persp',), projection='perspective',
                              target=(1.5,0,0),camera_direction=(1,-2,1)) as result:
                self.assertEqual(result.views[0][1].metadata['projection'],'perspective')
            self.assertEqual(list(scratch.iterdir()),[])
if __name__ == '__main__': unittest.main(verbosity=2)
