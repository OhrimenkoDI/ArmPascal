import unittest

from compat.frontend import CompatibilityError, translate
from compat.string_project import StringProject


HEADER = 'procedure FillChar(Src:^Byte; Size:DWord; Value:Byte);'
UNIT = f'unit FillAdapter; {HEADER} implementation {HEADER} begin end; end.'
PROGRAM = 'program FillProbe; uses FillAdapter; var Dest:Byte; begin FillChar(@Dest,1,#0); end.'


def translated(program, *units):
    sources = [program, *units]
    paths = ['FillProbe.mpas', *(f'Unit{i}.mpas' for i in range(len(units)))]
    return translate(program, paths[0], project_string_storage=StringProject(sources, paths))[0]


class FillCharTests(unittest.TestCase):
    def test_imported_byte_formal(self):
        self.assertIn('FillChar(@Dest,1,System.Byte(0));', translated(PROGRAM, UNIT))

    def test_own_interface_and_implementation(self):
        source = UNIT.replace('begin end;', 'begin FillChar(Src,0,#0); end;')
        self.assertIn('FillChar(Src,0,System.Byte(0));', translated(source))

    def test_exact_record_pointer_keeps_its_address(self):
        source = PROGRAM.replace('var Dest:Byte;', 'type TBlock=record F:Byte; end; PBlock=^TBlock; var Dest:PBlock;')
        source = source.replace('@Dest,1', 'Dest,SizeOf(Dest^)')
        self.assertIn('FillChar(System.PByte(Dest),SizeOf(Dest^),System.Byte(0));', translated(source, UNIT))
        shadow = source.replace('begin FillChar', 'procedure Shadow(Dest:DWord); begin FillChar').replace('end.', 'end; begin end.')
        self.assertNotIn('System.PByte(Dest)', translated(shadow, UNIT))

    def test_ordinary_or_unproven_call_keeps_literal_diagnostic(self):
        options = (
            (PROGRAM.replace('uses FillAdapter; ', ''), ()),
            (PROGRAM, (UNIT.replace('Value:Byte', 'Value:Word'),)),
            (PROGRAM, (UNIT.replace('Src:^Byte', 'var Src:Byte'),)),
            (PROGRAM.replace('#0', '#0+1'), (UNIT,)),
            (PROGRAM.replace('#0', '#1'), (UNIT,)),
            (PROGRAM.replace('FillChar(@Dest', 'FillAdapter.FillChar(@Dest'), (UNIT,)),
            (PROGRAM.replace('var Dest:Byte;', 'var Dest:Byte; FillChar:Word;'), (UNIT,)),
            (PROGRAM.replace('uses FillAdapter;', 'uses FillAdapter, Alternate;'),
             (UNIT, UNIT.replace('FillAdapter', 'Alternate'))),
        )
        for program, units in options:
            with self.subTest(program=program, units=units):
                with self.assertRaisesRegex(CompatibilityError, 'MP001'):
                    translated(program, *units)

    def test_with_keeps_diagnostic_only_inside_body(self):
        source = PROGRAM.replace('var Dest:Byte;',
            'type TFields=record Count:Byte; end; var R:TFields; Dest:Byte;')
        outside = source.replace('begin FillChar', 'begin with R do begin Count:=5; end; FillChar')
        self.assertIn('FillChar(@Dest,1,System.Byte(0));', translated(outside, UNIT))
        inside = source.replace('begin FillChar(@Dest,1,#0);',
                                'begin with R do begin FillChar(@Dest,1,#0); end;')
        with self.assertRaisesRegex(CompatibilityError, 'MP001'):
            translated(inside, UNIT)
