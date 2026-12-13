"""Narrow Char-to-Byte conversion of a dereferenced imported array element."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from compat.frontend import CompatibilityError, original_location, translate
from compat.string_project import StringProject
from compat.strings import project_symbols


CELLS = 'unit Cells; const Last=255; var P:^array[Last] of Char; I:Word; implementation end.'
HEADER = 'procedure Take(B:Byte);'
READER = f'unit Reader; {HEADER} var Seen:DWord; implementation {HEADER} begin Seen:=B; end; end.'
CALL = 'Take(P^[I]);'
MAIN = ('program CharInput; uses Cells, Reader; var Storage:array[0..255] of Byte; '
        'begin Storage[5]:=250; P:=@Storage; I:=5; Take(P^[I]); while true do; end.')


def convert(main=MAIN, cells=CELLS, reader=READER, extra=()):
    sources = [main, cells, reader, *extra]
    paths = [text.split()[1].rstrip(';')+'.mpas' for text in sources]
    project = StringProject(sources, paths)
    routines, strings, types, records, chars = project_symbols(sources, paths, with_char_types=True)
    return translate(main, paths[0], target='STM32H743VI', project_string_storage=project,
                     project_routines=routines, project_strings=strings, project_string_types=types,
                     project_records=records, project_char_types=chars)


class ImportCharArgumentTests(unittest.TestCase):
    def unchanged(self, main=MAIN, **changes):
        code, _ = convert(main=main, **changes)
        self.assertNotIn('system.byte(', ''.join(code.lower().split()))

    def test_exact_program_rewrites_only_the_argument(self):
        for bounds in ('Last', '0..255'):
            for index in ('Word', 'Byte'):
                cells = CELLS.replace('Last]', bounds+']').replace('I:Word', 'I:'+index)
                with self.subTest(bounds=bounds, index=index):
                    code, mapping = convert(cells=cells)
                    expected = MAIN[MAIN.index('begin'):].replace(CALL, 'Take(System.Byte(P^[I]));')
                    self.assertTrue(code.endswith(expected), code)
                    self.assertEqual(code.count('P^[I]'), 1)
                    self.assertEqual(original_location(mapping, 1, code.index('while')+1),
                                     (1, MAIN.index('while')+1))

    def test_repeated_calls_and_unrelated_uses(self):
        main = MAIN.replace('var Storage:', 'var Sample:Char; Storage:').replace(CALL, CALL+' Sample:=P^[I]; '+CALL)
        code, _ = convert(main)
        self.assertIn('Take(System.Byte(P^[I])); Sample:=P^[I]; Take(System.Byte(P^[I]));', code)

    def test_mutable_parameter_or_other_type_cannot_receive_a_temporary(self):
        for formal in ('var B:Byte', 'const B:Byte', 'B:Word', 'B:Char', 'B:DWord', 'B,C:Byte'):
            with self.subTest(formal=formal):
                self.unchanged(reader=READER.replace('B:Byte', formal))

    def test_interface_and_implementation_must_agree(self):
        for formal in ('var B:Byte', 'B:Word', 'B:Byte; C:Word'):
            changed = HEADER.replace('B:Byte', formal)
            for public in (True, False):
                reader = (READER.replace(HEADER, changed, 1) if public else
                          changed.join(READER.rsplit(HEADER, 1)))
                with self.subTest(formal=formal, public=public):
                    self.unchanged(reader=reader)
        self.unchanged(reader=READER.replace(HEADER, '', 1))
        self.unchanged(reader=READER.rsplit(HEADER, 1)[0]+'end.')

    def test_both_variables_must_be_public_and_from_the_same_unit(self):
        self.unchanged(cells=CELLS.replace('var P:', 'implementation var P:').replace('implementation end.', 'end.'))
        self.unchanged(cells=CELLS.replace('I:Word; implementation', 'implementation var I:Word;'))
        self.unchanged(cells=CELLS.replace('I:Word;', ''), reader=READER.replace('var Seen:', 'var I:Word; Seen:'))
        self.unchanged(cells=CELLS.replace('I:Word;', ''), main=MAIN.replace('var Storage:', 'var I:Word; Storage:'))

    def test_unverified_element_and_index_types(self):
        for old, new in (('of Char', 'of Byte'), ('of Char', 'of Word'),
                         ('I:Word', 'I:DWord'), ('I:Word', 'I:Real'), ('I:Word', 'I:^Byte')):
            with self.subTest(new=new):
                self.unchanged(cells=CELLS.replace(old, new))
        with self.assertRaisesRegex(CompatibilityError, 'MP016'):
            convert(MAIN.replace('P:=@Storage; ', ''), cells=CELLS.replace('^array', 'array'))

    def test_direct_uses_and_unique_owners(self):
        for uses in ('Cells', 'Reader', 'Cells, Reader, Missing'):
            with self.subTest(uses=uses):
                self.unchanged(MAIN.replace('Cells, Reader', uses))
        for declaration in ('var I:Word;', 'var P:^array[0..255] of Char;', HEADER):
            for imports in ('Other, Cells, Reader', 'Cells, Reader, Other'):
                with self.subTest(declaration=declaration, imports=imports):
                    other = 'unit Other; '+declaration+' implementation end.'
                    self.unchanged(MAIN.replace('Cells, Reader', imports), extra=(other,))
        self.unchanged(extra=(CELLS,))
        self.unchanged(extra=(READER,))

    def test_local_and_enum_shadowing(self):
        for name in ('P', 'I', 'Take', 'System', 'Byte'):
            for declaration in ('var '+name+':Word;', 'type TNames=(One,'+name+',LastItem);'):
                with self.subTest(declaration=declaration):
                    self.unchanged(MAIN.replace('var Storage:', declaration+' var Storage:'))

    def test_with_and_shadowing_formals(self):
        main = MAIN.replace('var Storage:', 'var R:record I:Word; end; Storage:')
        self.unchanged(main.replace(CALL, 'with R do '+CALL))
        for formal in ('P:Pointer', 'I:Word', 'Take:Byte'):
            with self.subTest(formal=formal):
                proc = 'procedure Probe('+formal+'); begin '+CALL+' end; '
                self.unchanged(MAIN.replace(CALL, '').replace('begin Storage', proc+'begin Storage'))

    def test_same_verified_unit_may_export_both(self):
        cells = CELLS.replace('implementation end.', READER.split('unit Reader; ')[1])
        code, _ = convert(MAIN.replace('Cells, Reader', 'Cells'), cells=cells)
        self.assertIn('Take(System.Byte(P^[I]));', code)

    def test_only_a_whole_argument_in_a_simple_call(self):
        for call in ('Take(P^[I+1]);', 'Take(P^[0]);', 'Take(P^[I],1);', 'Take(P^[I]+1);',
                     'Take(Other.P^[I]);', 'Other.Take(P^[I]);', 'Take(P^[Other.I]);',
                     'Take(P[I]);', 'Sample:=Take(P^[I]);'):
            with self.subTest(call=call):
                self.unchanged(MAIN.replace(CALL, call))


if __name__ == '__main__':
    unittest.main()
