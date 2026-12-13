"""Verify the reproducible FPv4-SP compiler source patch."""
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('thumb_patch', ROOT/'fpc-arm/patch_thumb_fpu.py')
patch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(patch)


class DoubleCopyTests(unittest.TestCase):
    def setUp(self):
        self.source = (ROOT/'fpc-arm/source/compiler/arm/cgcpu.pas').read_text('ascii')
        self.patched = patch.patch_thumb2_fpu(self.source)

    def test_patch_repeated(self):
        self.assertEqual(patch.patch_thumb2_fpu(self.patched), self.patched)
        body = self.patched.split('procedure tthumb2cgarm.a_loadmm_reg_reg(')[1].split(
            'procedure tthumb2cgarm.a_loadmm_ref_reg(')[0]
        self.assertIn('if current_settings.fputype=fpu_vfpv3_d16 then', body)
        self.assertIn('if current_settings.fputype=fpu_fpv4_s16 then', body)
        self.assertIn('cg64.a_loadmm_reg_intreg64(list,OS_F64,reg1,bits);', body)
        self.assertIn('cg64.a_loadmm_intreg64_reg(list,OS_F64,bits,reg2);', body)
        self.assertEqual(body.count('bits: tregister64;'), 1)

    def test_patch_refuses_partial_or_drifted_source(self):
        for needle in ('bits: tregister64;', 'OS_F64,reg1,bits);', 'tthumb2cgarm.a_loadmm_reg_reg('):
            with self.subTest(needle=needle), self.assertRaises(ValueError):
                patch.patch_fpv4_copy(self.patched.replace(needle, ''))
