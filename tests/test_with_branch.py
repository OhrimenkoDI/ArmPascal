"""IF branches in a structured WITH must resolve both fields of each copy."""
import unittest
from compat.frontend import translate, CompatibilityError, original_location
from test_string_imports import convert

HEADER = ('program Choice;\n'
          'type T=record Orig:Byte;Mirror:Word;end;\n'
          '     TText=record Head:string[4];end;\n'
          'var Item:T;\n')
BODY = 'begin\n  with Item do begin\n    %s\n  end;\nend.'
COPY = 'if Orig=1 then Mirror:=Orig else Mirror:=0;'


class WithBranchTests(unittest.TestCase):
    def rejected(self, source):
        with self.assertRaises(CompatibilityError) as caught:
            translate(source, 'Choice.mpas')
        self.assertEqual(caught.exception.code, 'MP016')
        return caught.exception

    def test_previously_rejected_byte_to_word_cases(self):
        for name, destination in (('Orig','Mirror'), ('Tag','Value')):
            statement = f'if {name}=1 then {destination}:={name}'
            header = HEADER.replace('Orig',name).replace('Mirror',destination)
            generated, mapping = translate(header+BODY % statement)
            self.assertIn(statement, generated)
            self.assertIn('Head:array[0..4] of System.Byte', generated)
            col = 5+statement.rindex(name)
            self.assertEqual(original_location(mapping, 7, col), (7, col))

    def test_type_matrix_in_each_branch(self):
        for src, width in [('Byte', 8), ('Word', 16), ('DWord', 32)]:
            for dest, bits in [('Byte', 8), ('Word', 16), ('DWord', 32)]:
                header = HEADER.replace('Orig:Byte;Mirror:Word;',f'Gate:Byte;Orig:{src};Mirror:{dest};')
                for statement in (
                    'if Gate=1 then Mirror:=Orig else Gate:=0',
                    'if Gate=1 then Gate:=0 else begin Mirror:=Orig; end',
                ):
                    with self.subTest(src=src, dest=dest, statement=statement):
                        source = header+BODY % statement
                        if width > bits:
                            error = self.rejected(source)
                            self.assertIn('narrow', str(error))
                            self.assertEqual((error.line,error.column), (7,5+statement.index('Orig')))
                        else:
                            self.assertIn(statement, translate(source)[0])

    def test_sequence_and_following_string_access(self):
        header = HEADER.replace('Mirror:Word;', 'Mirror,Later:Word;')+'var LabelRec:TText;\n'
        statement = ('if (Orig<>0) then begin Mirror:= {copy} oRiG; end else Mirror:=Later; '
                     'if Mirror>0 then Later:=Mirror; Orig:=1')
        source = header+(BODY % statement).replace('  end;\nend.', "  end;\n  LabelRec.Head:='XY';\nend.")
        generated, _ = translate(source)
        self.assertIn(statement, generated)
        self.assertIn("MikroStringAssignLiteral(LabelRec.Head,'XY')", generated)

    def test_shadowed_source_and_destination(self):
        header = HEADER.replace('Orig:Byte;', 'Gate,Orig:Byte;')
        branch = BODY % 'if Gate=1 then Gate:=0 else Mirror:=Orig'
        for decl in ('var Orig:Byte;', 'var Mirror:Word;', 'const oRiG=1;',
                     'type E=(Orig, Other);', 'type Word=Byte;', 'type Byte=Word;',
                     'type U=record Orig:Byte;end;', 'var Item:T;'):
            with self.subTest(decl=decl):
                self.rejected(header+decl+'\n'+branch)
        for signature in ('procedure Run(Orig:Byte);', 'procedure Run(Item:T);',
                          'procedure Run; var Mirror:Word;', 'procedure Run; var Orig:Byte;'):
            with self.subTest(signature=signature):
                self.rejected(header+signature+'\n'+branch[:-1]+';\nbegin end.')

    def test_imports(self):
        header = HEADER.replace('Orig:Byte;', 'Gate,Orig:Byte;')
        source = (header+BODY % 'if Gate=1 then Mirror:=Orig').replace('program Choice;', 'program Choice;uses Aux;')
        unit = 'unit Aux;var Other:Word;implementation end.'
        self.assertIn('Mirror:=Orig', convert(source, unit)[0])
        for imported in ((), (unit, unit), (unit.replace('Other','Orig'),),
                         (unit.replace('Other','Item'),), (unit.replace('Other','Mirror'),)):
            with self.subTest(imported=imported), self.assertRaisesRegex(CompatibilityError, 'MP016'):
                convert(source, *imported)

    def test_rejects_nonfields_and_invalid_delimiters(self):
        for piece in ('Orig:=Orig', 'Mirror:=Missing', 'Missing:=Orig', 'Mirror:=Item.Orig',
                      'Item.Mirror:=Orig', 'Mirror:=Orig[0]', 'Mirror:=Orig+1', 'Mirror:=ReadValue()',
                      'Mirror:=(Orig)', 'Mirror:=Orig^', 'Mirror:=Orig Mirror:=Orig', 'Mirror:=Orig*2',
                      'begin Mirror:=Orig; Orig:=1; end', 'if Orig=1 then Mirror:=Orig',
                      'with Item do begin Mirror:=Orig end', 'Mirror:=', 'begin end'):
            for prefix in ('if Orig=1 then ', 'if Orig=1 then Mirror:=1 else '):
                with self.subTest(prefix=prefix, piece=piece):
                    self.rejected(HEADER+BODY % (prefix+piece))
        for statement in ('if Orig=Mirror then Mirror:=Orig', 'if Orig:=Mirror then Mirror:=Orig',
                          'if Orig=1 then Mirror:=Orig; else Mirror:=Orig',
                          'if Orig=1 then Mirror:=Orig else Mirror:=Orig else Mirror:=Orig',
                          'if Orig=1 then Mirror:=Orig else', 'if Orig=1 then Mirror:=Orig+1 else Orig:=0'):
            with self.subTest(statement=statement):
                self.rejected(HEADER+BODY % statement)

    def test_unsupported_field_types_and_unresolved_with(self):
        for field in ('Short', 'Real', 'LongInt', 'Char', '^Byte', 'array[0..1]of Byte', 'string[4]'):
            header = HEADER.replace('Orig:Byte;', 'Gate:Byte;Orig:'+field+';')
            with self.subTest(field=field):
                self.rejected(header+BODY % 'if Gate=1 then Mirror:=Orig')
        self.rejected(HEADER+'begin with Item do '+COPY+' end.')
        self.rejected(HEADER.replace('T=record','T=packed record')+BODY % COPY)
        self.rejected(HEADER.replace('Orig:Byte;Mirror:Word;',
                                     'case Byte of 0:(Orig:Byte);1:(Mirror:Word);')+BODY % COPY)


if __name__ == '__main__':
    unittest.main()
