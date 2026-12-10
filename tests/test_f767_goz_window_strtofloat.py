from pathlib import Path
import tempfile
import unittest

from compat.fixes import prepare_fixed_sources
from compat.frontend import CompatibilityError, tokenize, translate
from compat.goz_window_strtofloat import AERO_FIX, FIX, G2T_FIX, TARGET, source_for_target, verify_call
from compat.project import read_source


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Window/Libs/uLibProc.mpas'


def significant(source):
    return [token for token in tokenize(source) if token.kind not in ('comment','space')]


@unittest.skipUnless(SOURCE.is_file(),'GOZ-Window snapshot is not installed')
class GozWindowStrToFloatTests(unittest.TestCase):
    def setUp(self):
        self.source = read_source(SOURCE)[0]
        _, _, self.applied = prepare_fixed_sources([SOURCE],[self.source],(FIX,))

    def test_exact_module_target_and_call(self):
        self.assertEqual(source_for_target(self.applied,TARGET,'VFPV3_D16'),str(SOURCE))
        self.assertIsNone(source_for_target([],TARGET,'SOFT'))
        verify_call(significant(self.source))

    def test_different_sha_or_fpu_mode_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'FIX001.*requires STM32F767ZI'):
            source_for_target(self.applied,'STM32H743VI','VFPV3_D16')
        with self.assertRaisesRegex(ValueError,'FIX001.*requires the hardware FPU'):
            source_for_target(self.applied,TARGET,'SOFT')
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)/SOURCE.name
            path.write_bytes(SOURCE.read_bytes()+b' ')
            with self.assertRaisesRegex(ValueError,'FIX001.*unchanged uLibProc'):
                prepare_fixed_sources([path],[read_source(path)[0]],(FIX,))

    def test_scope_retains_signature_and_preprocessing_order(self):
        for before,after,reason in (
            ('str50:string[500]','str50:string[50]','verified str50'),
            ('StrToFloat(str50)','StrToFloat(source)','proven NumStrF'),
            ('rtrim(str50);\r\n  result:=StrToFloat','result:=StrToFloat','proven NumStrF'),
        ):
            changed = self.source.replace(before,after,1)
            self.assertNotEqual(changed,self.source)
            with self.subTest(change=after), self.assertRaisesRegex(ValueError,reason):
                verify_call(significant(changed))

    def test_only_the_scoped_call_imports_the_converter(self):
        probe = ('unit uLibProc; function NumStrF(var source:string;n:word):real; '
                 'implementation var str50:string[500]; '
                 'procedure NumStrS(var source,dest:string;n:word); begin end; '
                 'function NumStrF(var source:string;n:word):real; begin '
                 'NumStrS(source,str50,n); ltrim(str50); rtrim(str50); '
                 'result:=StrToFloat(str50); end; end.')
        generic,_ = translate(probe,target=TARGET)
        self.assertIn('MikroStrings.MikroStrToFloat(str50)',generic)
        self.assertNotIn('APCGozWindowReal',generic)
        generated,_ = translate(probe,target=TARGET,goz_window_strtofloat=True)
        self.assertIn('APCGozWindowReal.ParseDecimal(str50)',generated)
        self.assertIn('MikroStrings.MikroRtrim(str50)',generated)
        unrelated = 'program Test; var S:string[50]; Number:Real; begin Number:=StrToFloat(S); end.'
        generic,_ = translate(unrelated,target=TARGET)
        self.assertIn('MikroStrings.MikroStrToFloat(S)',generic)
        self.assertNotIn('APCGozWindowReal',generic)

class AeroStrToFloatTests(unittest.TestCase):
    def test_pinned_aero_extractor_and_decimal_suffix(self):
        path = SOURCE.parents[2]/'Aero15t'/'Libs/uLibProc.mpas'
        if not path.is_file():
            self.skipTest('Aero15t snapshot is not installed')
        source = read_source(path)[0]
        prepared,remaining,applied = prepare_fixed_sources([path],[source],(AERO_FIX,))
        self.assertFalse(remaining)
        self.assertEqual(prepared,[source])
        self.assertEqual(source_for_target(applied,TARGET,'VFPV3_D16'),str(path))
        guards,append = verify_call(significant(source))
        self.assertEqual(len(guards),3)
        self.assertEqual(source[append:append+5],'str50')
        with self.assertRaisesRegex(ValueError,'aero15t-strtofloat.*unchanged uLibProc'):
            prepare_fixed_sources([SOURCE],[read_source(SOURCE)[0]],(AERO_FIX,))


class GozG2TStrToFloatTests(unittest.TestCase):
    def test_exact_g2t_extractor_and_suffix(self):
        path = SOURCE.parents[2]/'GOZ-G2T'/'Libs/uLibProc.mpas'
        if not path.is_file():
            self.skipTest('GOZ-G2T snapshot is not installed')
        source = read_source(path)[0]
        prepared,remaining,applied = prepare_fixed_sources([path],[source],(G2T_FIX,))
        self.assertFalse(remaining)
        self.assertEqual(prepared,[source])
        self.assertEqual(source_for_target(applied,TARGET,'VFPV3_D16'),str(path))
        guards,append = verify_call(significant(source))
        self.assertEqual(len(guards),3)
        self.assertIn('if c>=System.High(receiver)',guards[-1][2])
        self.assertEqual(source[append:append+5],'str50')
        with self.assertRaisesRegex(ValueError,'FIX001.*goz-g2t-strtofloat'):
            prepare_fixed_sources([SOURCE],[read_source(SOURCE)[0]],(G2T_FIX,))
        variants = (("str50:=str50+'.0'", "str50:=str50+'.1'",'proven NumStrF'),
                    ('receiver[c]:=source[s]','receiver[c+1]:=source[s]','field extractor'))
        for before,after,diagnostic in variants:
            self.assertIn(before,source)
            with self.subTest(after=after), self.assertRaisesRegex(ValueError,diagnostic):
                verify_call(significant(source.replace(before,after,1)))
