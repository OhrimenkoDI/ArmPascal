"""Guard the bounded IF grammar used by the string-bearing record adapter."""
import unittest
from compat.frontend import translate, CompatibilityError, original_location
from test_string_imports import convert

HEADER = ('program Choice;\n'
          'type T=record Tag:Byte;Value:Word;end;\n'
          '     TText=record Head:string[4];end;\n'
          'var Item:T;\n')
BODY = 'begin\n  with Item do begin\n    %s\n  end;\nend.'
CHOICE = 'if Tag=1 then Value:=42 else Value:=0;'


class WithIfTests(unittest.TestCase):
    def rejected(self, source):
        with self.assertRaises(CompatibilityError) as caught:
            translate(source, 'Choice.mpas')
        self.assertEqual(caught.exception.code, 'MP016')
        return caught.exception

    def test_comparisons_and_statement_boundaries(self):
        for op in ('=', '<>', '<', '<=', '>', '>='):
            statement = (f'Value:=1; IF (TaG {{read}} {op} $FF) THEN begin Value:=65535; end '
                         'else begin Value:=0 end; if Value=0 then Tag:=255')
            with self.subTest(op=op):
                source = HEADER+BODY % statement
                generated, mapping = translate(source, 'Choice.mpas')
                self.assertIn(statement, generated)
                self.assertIn('Head:array[0..4] of System.Byte', generated)
                column = generated.splitlines()[6].index('Tag:=255') + 1
                self.assertEqual(original_location(mapping, 7, column),
                                 (7, source.splitlines()[6].index('Tag:=255')+1))

    def test_simple_else_and_following_statement(self):
        src = HEADER+'var LabelRec:TText;\n'+BODY % CHOICE
        src = src.replace('  end;\nend.', "  end;\n  LabelRec.Head:='OK';\nend.")
        generated, _ = translate(src)
        self.assertIn(CHOICE, generated)
        self.assertIn("MikroStringAssignLiteral(LabelRec.Head,'OK')", generated)

    def test_scoped_name_collisions(self):
        for declaration in ('var Tag:Byte;', 'var Value:Word;', 'const Tag=0;',
                            'type E=(Tag,Other);', 'type Word=Byte;', 'type Byte=Word;'):
            with self.subTest(declaration=declaration):
                self.rejected(HEADER+declaration+'\n'+BODY % CHOICE)
        for signature in ('procedure Run(Tag:Byte);', 'procedure Run(Item:T);',
                          'procedure Run; var Value:Word;', 'procedure Run; var Tag:Byte;'):
            with self.subTest(signature=signature):
                nested = (BODY % CHOICE)[:-1]+';'
                self.rejected(HEADER+signature+'\n'+nested+'\nbegin end.')

    def test_imports(self):
        source = (HEADER+BODY % CHOICE).replace('program Choice;', 'program Choice;uses Aux;')
        unit = 'unit Aux;var Other:Word;implementation end.'
        self.assertIn(CHOICE, convert(source, unit)[0])
        for imported in ((), (unit, unit), (unit.replace('Other','Value'),),
                         (unit.replace('Other','Item'),), (unit.replace('Other','Tag'),)):
            with self.subTest(imported=imported), self.assertRaisesRegex(CompatibilityError, 'MP016'):
                convert(source, *imported)

    def test_limits_and_incomplete_syntax(self):
        for stmt in (
            'if Unknown=0 then Tag:=1', 'if Tag=0 then Missing:=1', 'if Tag=256 then Value:=1',
            'if Value=$10000 then Tag:=1', 'if Tag=0 then Value:=65536',
            'if Tag=1 then Value:=0 else Tag:=256', 'if Tag=1 then Tag:=Value',
            'if Tag=1 then Value:=F()', 'if F()=0 then Tag:=1', 'if Tag=0 and Value=1 then Tag:=1',
            'if Item.Tag=1 then Tag:=0', 'if Tag=1 then begin Tag:=1; Value:=2 end',
            'if Tag=1 then if Tag=2 then Value:=3', 'if Tag=1 then with Item do Value:=3',
            'if Tag=1 then Tag:=1; else Tag:=2', 'if Tag=1 then Tag:=1 else Tag:=2 else Tag:=3',
            'if Tag=1 then Tag:=1 Value:=2', 'if Tag=1 then Tag:=-1', 'if Tag=1 then Tag:=1+2',
            'if Tag=1 then Tag:=1 else', 'if', 'if (', 'if Tag', 'if Tag=1',
            'if (Tag=1 then Tag:=1', 'if Tag=1 then', 'if Tag=1 then begin end',
        ):
            with self.subTest(stmt=stmt):
                self.rejected(HEADER+BODY % stmt)

    def test_type_and_target_guards(self):
        for replacement in ('packed record Tag:Byte;Value:Word;', 'record Tag:Integer;Value:Word;',
                            'record Tag:Byte;Value:Char;', 'record Tag:Byte;Value:string[4];',
                            'record case Byte of 0:(Tag:Byte);1:(Value:Word);'):
            with self.subTest(replacement=replacement):
                self.rejected(HEADER.replace('record Tag:Byte;Value:Word;', replacement)+BODY % CHOICE)
        self.rejected(HEADER+'begin with Item do '+CHOICE+' end.')
        self.rejected(HEADER+BODY.replace('with Item','with Missing') % CHOICE)

    def test_rejection_reports_original_literal(self):
        error = self.rejected(HEADER+BODY % 'if Tag=256 then Value:=2;')
        self.assertEqual((error.line, error.column), (7, 12))


if __name__ == '__main__':
    unittest.main()
