"""Direct copies between unambiguous fields of one verified WITH target."""
import unittest
from compat.frontend import translate, CompatibilityError, original_location
from test_string_imports import convert

HEADER = ('program Pair;\n'
          'type T=record Orig:Byte;Mirror:Word;end;\n'
          '     TText=record Head:string[4];end;\n'
          'var Item:T;\n')
BODY = 'begin\n  with Item do begin\n    %s\n  end;\nend.'
COPY = 'Mirror:=Orig;'


class WithCopyTests(unittest.TestCase):
    def rejected(self, source):
        with self.assertRaises(CompatibilityError) as caught:
            translate(source, 'Pair.mpas')
        self.assertEqual(caught.exception.code, 'MP016')
        return caught.exception

    def test_complete_unsigned_matrix_and_position(self):
        for src, width in [('Byte', 8), ('Word', 16), ('DWord', 32)]:
            for dest, bits in [('Byte', 8), ('Word', 16), ('DWord', 32)]:
                with self.subTest(src=src, dest=dest):
                    header = HEADER.replace('Orig:Byte;Mirror:Word;', f'Orig:{src};Mirror:{dest};')
                    source = header+BODY % COPY
                    if width > bits:
                        error = self.rejected(source)
                        self.assertEqual((error.line, error.column), (7, 13))
                        self.assertIn('narrow', str(error))
                        continue
                    generated, mapping = translate(source, 'Pair.mpas')
                    self.assertIn('Head:array[0..4] of System.Byte', generated)
                    self.assertIn(COPY, generated)
                    self.assertEqual(original_location(mapping, 7, 13), (7, 13))

    def test_order_chaining_and_unrelated_string_assignment(self):
        source = HEADER.replace('Mirror:Word;', 'Mirror,Later:Word;')+'var LabelRec:TText;\n'
        statement = ('Orig:=255; mIrRoR {destination}:= {source}oRiG; '
                     'if Mirror=255 then Orig:=1; Later:=Mirror')
        source += (BODY % statement).replace('  end;\nend.', "  end;\n  LabelRec.Head:='XY';\nend.")
        generated, _ = translate(source)
        self.assertIn(statement, generated)
        self.assertIn("MikroStringAssignLiteral(LabelRec.Head,'XY')", generated)

    def test_shadowing_and_ambiguous_names(self):
        for decl in ('var Orig:Byte;', 'var Mirror:Word;', 'const Orig=1;',
                     'type E=(oRiG, Other);', 'type Word=Byte;', 'type Byte=Word;',
                     'type U=record Orig:Byte;end;', 'var Item:T;'):
            with self.subTest(decl=decl):
                self.rejected(HEADER+decl+'\n'+BODY % COPY)
        for signature in ('procedure Run(Orig:Byte);', 'procedure Run(Item:T);',
                          'procedure Run; var Mirror:Word;', 'procedure Run; var Orig:Byte;'):
            with self.subTest(signature=signature):
                nested = (BODY % COPY)[:-1]+';'
                self.rejected(HEADER+signature+'\n'+nested+'\nbegin end.')

    def test_imports_require_unique_owner_and_no_collision(self):
        source = (HEADER+BODY % COPY).replace('program Pair;', 'program Pair;uses Aux;')
        unit = 'unit Aux;var Other:Word;implementation end.'
        self.assertIn(COPY, convert(source, unit)[0])
        for imported in ((), (unit, unit), (unit.replace('Other','Orig'),),
                         (unit.replace('Other','Item'),), (unit.replace('Other','Mirror'),)):
            with self.subTest(imported=imported), self.assertRaisesRegex(CompatibilityError, 'MP016'):
                convert(source, *imported)

    def test_rejects_other_storage_and_expressions(self):
        for statement in (
            'Orig:=Orig', 'Mirror:=mIrRoR', 'Mirror:=Missing', 'Missing:=Orig',
            'Mirror:=Item.Orig', 'Item.Mirror:=Orig', 'Mirror:=Orig[0]',
            'Mirror:=Orig+1', 'Mirror:=ReadValue()', 'Mirror:=(Orig)',
            'Mirror:=Orig^', 'Mirror:=Orig Mirror:=Orig', 'Mirror:=Orig*2',
            'if Orig=1 then Mirror:=Orig', 'with Item do begin Mirror:=Orig end',
        ):
            with self.subTest(statement=statement):
                self.rejected(HEADER+BODY % statement)
        for alt in ('Orig:Short;', 'Orig:Char;', 'Orig:Real;', 'Orig:Integer;',
                    'Orig:^Byte;', 'Orig:array[0..1]of Byte;', 'Orig:string[4];'):
            with self.subTest(alt=alt):
                self.rejected(HEADER.replace('Orig:Byte;',alt)+BODY % COPY)

    def test_only_direct_plain_record_and_structured_target(self):
        for header in (
            HEADER.replace('T=record', 'T=packed record'),
            HEADER.replace('Orig:Byte;Mirror:Word;', 'case Byte of 0:(Orig:Byte);1:(Mirror:Word);'),
            HEADER.replace('var Item:T;', 'type TAlias=T;var Item:TAlias;'),
            HEADER.replace('type T=', 'type TSmall=Byte; T=').replace('Orig:Byte;', 'Orig:TSmall;'),
            HEADER.replace('var Item:T;', 'var Item:array[0..1] of T;'),
        ):
            with self.subTest(header=header):
                self.rejected(header+BODY % COPY)
        self.rejected(HEADER+'begin with Item do Mirror:=Orig; end.')


if __name__ == '__main__':
    unittest.main()
