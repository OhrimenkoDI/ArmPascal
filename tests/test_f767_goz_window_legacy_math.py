from pathlib import Path
import tempfile
import unittest

from compat.fixes import prepare_fixed_sources
from compat.frontend import translate
from compat.goz_window_legacy_math import ANGLE_FIX, POSITION_FIX, TARGET, source_for_target
from compat.project import read_source


ROOT = Path(__file__).resolve().parents[1]
UNIT = ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Window/Libs/uLibProc.mpas'


@unittest.skipUnless(UNIT.is_file(),'GOZ-Window snapshot is not installed')
class GozWindowLegacyMathTests(unittest.TestCase):
    def setUp(self):
        self.input = read_source(UNIT)[0]

    def test_exact_fixes_can_share_the_same_module(self):
        fixes=('goz-window-strtofloat','goz-window-vector-real',ANGLE_FIX,POSITION_FIX)
        texts,edits,applied=prepare_fixed_sources([UNIT],[self.input],fixes)
        self.assertEqual(source_for_target(applied,TARGET,'VFPV3_D16'),str(UNIT))
        generated,_=translate(texts[0],str(UNIT),target=TARGET,extra_edits=edits[UNIT],
                              goz_window_strtofloat=True,goz_window_vector_real=True,goz_window_atan2=True)
        self.assertEqual(generated.count('APCGozWindowReal.VectorAngle(Dy, Dx)'),1)
        self.assertIn('if st[i]=System.Ord(ch) then begin',generated)

    def test_angle_checks_fpu_target_and_signature(self):
        _,_,applied=prepare_fixed_sources([UNIT],[self.input],(ANGLE_FIX,))
        for target,fpu in ((TARGET,'SOFT'),('STM32H743VI','VFPV3_D16')):
            with self.assertRaisesRegex(ValueError,'FIX001.*hardware FPU'):
                source_for_target(applied,target,fpu)
        source=self.input.replace('atan2(dx,dy)','atan2(dy,dx)')
        with self.assertRaisesRegex(ValueError,'FIX001.*control flow'):
            translate(source,str(UNIT),target=TARGET,goz_window_strtofloat=True,
                      goz_window_vector_real=True,goz_window_atan2=True)

    def test_both_fixes_require_the_original_snapshot(self):
        with tempfile.TemporaryDirectory() as temporary:
            changed=Path(temporary)/UNIT.name
            changed.write_bytes(UNIT.read_bytes()+b' ')
            for fix in (ANGLE_FIX,POSITION_FIX):
                with self.subTest(fix=fix),self.assertRaisesRegex(ValueError,'FIX001.*unchanged uLibProc'):
                    prepare_fixed_sources([changed],[read_source(changed)[0]],(fix,))


if __name__=='__main__':
    unittest.main()
