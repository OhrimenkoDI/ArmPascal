from pathlib import Path
import json
import tempfile
import unittest
from compat.frontend import tokenize, translate, CompatibilityError, original_location
from compat.project import inspect_project


class FrontendTests(unittest.TestCase):
    def test_comments_are_not_translated(self):
        text = 'unit Demo; // string sbit Hi(0x10)\r\nimplementation end.'
        generated, _ = translate(text)
        self.assertIn('// string sbit Hi(0x10)', generated)
        self.assertIn('interface uses MikroTypes, MikroCompat, MikroStrings;', generated)

    def test_literals_are_single_tokens(self):
        tokens = tokenize("'it''s string sbit 0xAB' // end\n")
        self.assertEqual(tokens[0].kind, 'literal')
        self.assertEqual(tokens[0].text, "'it''s string sbit 0xAB'")

    def test_existing_uses_interface_and_case(self):
        code, _ = translate('UNIT Demo; INTERFACE USES Other; implementation end.')
        self.assertEqual(code.lower().count('interface'), 1)
        self.assertIn('uses MikroTypes, MikroCompat, MikroStrings, Other;', code)

    def test_program_byte_calls_and_hex(self):
        code, _ = translate('program P; begin x:=Hi(0x1234); end.')
        self.assertIn('MikroHi32($1234)', code)
        self.assertNotIn('interface', code)

    def test_type_aliases_and_record_packing_are_injected(self):
        source = 'unit P; var x: integer; b: boolean; r: real; implementation end.'
        code, _ = translate(source)
        self.assertIn('{$PACKRECORDS 4}', code)
        self.assertIn('uses MikroTypes, MikroCompat, MikroStrings;', code)
        self.assertIn('var x: integer; b: boolean; r: real;', code)

    def test_legacy_module_cannot_replace_runtime(self):
        for name in ['MikroTypes', 'MIKROCOMPAT', 'MikroStrings']:
            with self.subTest(name=name), self.assertRaisesRegex(CompatibilityError, 'MP015'):
                translate('unit '+name+'; implementation end.')

    def test_constants_are_readonly_in_each_module_form(self):
        for source in ['program P; begin end.', 'unit U; implementation end.',
                       'unit U; interface implementation end.']:
            with self.subTest(source=source):
                code, _ = translate(source)
                self.assertEqual(code.count('{$J-}'), 1)
                self.assertLess(code.index('{$mode objfpc}'), code.index('{$J-}'))

    def test_diagnostics_preserve_source_location(self):
        for feature in ['sbit', 'iv', 'ics', 'volatile', 'sfr', 'absolute', 'double', 'asm']:
            with self.subTest(feature=feature):
                with self.assertRaises(CompatibilityError) as cm:
                    translate('unit P;\r\n  '+feature+'\r\nimplementation end.', 'old.mpas')
                self.assertEqual((cm.exception.line, cm.exception.column), (2, 3))
                self.assertIn('old.mpas(2,3)', str(cm.exception))

    def test_conditionals_are_not_silently_removed(self):
        with self.assertRaisesRegex(CompatibilityError, 'MP011'):
            translate('unit P; {$IFDEF X} implementation end.')

    def test_basic_float_syntax_is_preserved(self):
        for expression in ['1.5', '400000000.0', '1e-3', 'value / 3']:
            with self.subTest(expression=expression):
                code, _ = translate('program P; begin x:='+expression+'; end.')
                self.assertIn(expression, code)

    def test_integer_array_range_is_not_float(self):
        code, _ = translate('unit P; const A: array[0..1] of byte=(1,2); implementation end.')
        self.assertIn('array[0..1]', code)

    def test_source_map_after_insertions_and_replacements(self):
        source = 'program P; begin a:=Hi(0x1234); MissingName:=0; end.'
        code, mapping = translate(source, 'P.mpas')
        self.assertEqual(original_location(mapping, 1, code.index('MissingName')+1),
                         (1, source.index('MissingName')+1))
        self.assertEqual(original_location(mapping, 1, code.index('MikroHi32')+1),
                         (1, source.index('Hi(')+1))

    def test_unterminated_tokens_fail(self):
        for source in ["'abc", "'abc\nnext", '{ abc', '(* abc', '0x']:
            with self.subTest(source=source), self.assertRaises(CompatibilityError): tokenize(source)

    def test_byte_name_shadowing_rejected(self):
        with self.assertRaisesRegex(CompatibilityError, 'MP013'):
            translate('unit P; function Hi(x:dword):byte; implementation end.')

    def test_project_snapshot_keeps_original_bytes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)/'old'; root.mkdir()
            project = root/'Old.mppar'
            project.write_bytes(b'[DEVICE]\r\nName=STM32H743VI\r\nClock=400000000\r\n[FILES]\r\nFile0=Old.mpas\r\nFile1=../outside.mpas\r\n')
            raw = b'unit Old; // \xcf\xf0\xe8\xe2\xe5\xf2\r\nimplementation end.\r\n'
            (root/'Old.mpas').write_bytes(raw)
            before = {p.name:p.read_bytes() for p in root.iterdir()}
            report = inspect_project(project, Path(temp)/'snap')
            self.assertEqual((Path(temp)/'snap/Old.mpas').read_bytes(), raw)
            self.assertEqual(before, {p.name:p.read_bytes() for p in root.iterdir()})
            self.assertEqual(report['externalPathsNotCopied'], ['../outside.mpas'])
            self.assertEqual(report['sourceFiles'], 1)
            with self.assertRaises(ValueError): inspect_project(project, root/'bad')
            with self.assertRaises(ValueError): inspect_project(project, Path(temp)/'snap')


if __name__ == '__main__': unittest.main()
