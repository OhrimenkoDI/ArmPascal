"""Imported writable string literals must bind to exactly one proven declaration."""
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from compat.frontend import CompatibilityError, original_location, translate
from compat.string_project import StringProject
from compat.strings import project_symbols


HEADER = ('function Observe(Key: Word; var Caption: TBig; var Units: TSmall; '
          'var LowText, HighText: TSmall): Boolean;')
TYPES = 'type TBig=string[12]; TSmall=string[8];'
CALL = "Observe(0,'Bounds','unit','123','123')"
WRAPPER = '__APCImportedFixedLiteral0'


def owner(name='Measure', *, public=HEADER, body=HEADER, types=TYPES):
    definition = body+' begin Result:=True; end;' if body else ''
    return f'unit {name}; {types} {public} implementation {definition} end.'


def client(statement=CALL+';', *, imports='Measure', declarations='', locals_='', parameter=''):
    uses = f'uses {imports};' if imports else ''
    return (f'unit Client; {uses} {declarations}\n'
            f'procedure RunProbe{parameter};\nimplementation\nprocedure RunProbe{parameter};\n'
            f'{locals_}\nbegin\n  {statement}\nend;\nend.\n')


def compile_client(source, *dependencies):
    sources = [source, *dependencies]
    paths = [text.split()[1].rstrip(';')+'.mpas' for text in sources]
    project = StringProject(sources, paths)
    routines, strings, types, records, chars = project_symbols(sources, paths, with_char_types=True)
    return translate(source, paths[0], target='STM32H743VI', project_string_storage=project,
                     project_routines=routines, project_strings=strings, project_string_types=types,
                     project_records=records, project_char_types=chars)


class ImportedFixedLiteralTests(unittest.TestCase):
    def reject(self, source, *dependencies):
        try:
            code, _ = compile_client(source, *dependencies)
        except CompatibilityError as error:
            self.assertIn(error.code, ('MP001', 'MP016'), str(error))
            self.assertEqual(error.path, 'Client.mpas')
        else:
            self.assertNotIn('__apcimportedfixedliteral', code.lower())

    def test_control_qualified_owner_and_repeated_statement(self):
        second = "Observe(1,'123456789012','','12345678','76543210')"
        code, _ = compile_client(client(CALL+'; '+second+';'), owner())
        self.assertEqual(code.count('procedure '+WRAPPER), 1)
        for call in (CALL, second):
            self.assertIn(call.replace('Observe', WRAPPER), code)
        actual = re.search(r'(?i)\bMeasure\.Observe\s*\(([^)]*)\)', code)
        self.assertIsNotNone(actual)
        buffers = [item.strip().lower() for item in actual[1].split(',')[1:]]
        self.assertEqual(len(buffers), 4)
        self.assertEqual(len(set(buffers)), 4)
        for kind, count in (('TBig', 1), ('TSmall', 3)):
            self.assertEqual(len(re.findall(r'(?i)\bMeasure\.'+kind+r'\b', code)), count)

    def test_call_and_following_statement_source_positions(self):
        def position(text, name):
            prefix = text[:text.index(name)]
            return prefix.count('\n')+1, len(prefix.rsplit('\n', 1)[-1])+1

        source = client(CALL+'; MissingName:=0;')
        code, mapping = compile_client(source, owner())
        for new, old in ((CALL.replace('Observe', WRAPPER), CALL), ('MissingName', 'MissingName')):
            with self.subTest(token=old):
                self.assertEqual(original_location(mapping, *position(code, new)), position(source, old))

    def test_user_defined_wrapper_name_is_not_reused(self):
        collision = 'var __apcImportedFixedLiteral0: Word;'
        for declarations, types in ((collision, TYPES), ('', TYPES+' '+collision)):
            with self.subTest(local=bool(declarations)):
                code, _ = compile_client(client(declarations=declarations), owner(types=types))
                self.assertNotIn('procedure '+WRAPPER, code)
                self.assertIn('procedure __APCImportedFixedLiteral1', code)
                self.assertIn(CALL.replace('Observe', '__APCImportedFixedLiteral1'), code)

    def test_two_direct_exporters_in_both_orders(self):
        other = owner('Second').replace('TBig', 'TName').replace('TSmall', 'TText')
        for imports, providers in (('Measure, Second', (owner(), other)),
                                   ('Second, Measure', (other, owner()))):
            with self.subTest(imports=imports):
                self.reject(client(imports=imports), *providers)

    def test_only_direct_public_routines_with_a_body(self):
        bridge = 'unit Bridge; uses Measure; implementation end.'
        self.reject(client(imports='Bridge'), bridge, owner())
        self.reject(client(imports='Measure, Missing'), owner())
        self.reject(client(imports=''), owner())
        self.reject(client(), owner(public=''))
        self.reject(client(), owner(body=''))
        self.reject(client(), owner(types='', body=TYPES+' '+HEADER))

    def test_incomplete_signature_match(self):
        changes = [('Key: Word', 'Key: Byte'), ('Boolean', 'Word'), ('var Units', 'const Units'),
                   ('Caption: TBig', 'Caption: TSmall'), ('HighText: TSmall', 'HighText: TBig'),
                   ('LowText, HighText', 'LowText')]
        for old, new in changes:
            altered = HEADER.replace(old, new)
            for part in ('public', 'body'):
                with self.subTest(old=old, new=new, part=part):
                    self.reject(client(), owner(**{part: altered}))

    def test_same_capacity_cannot_hide_a_different_var_type(self):
        same_size = TYPES+' TEqual=string[8];'
        self.reject(client(), owner(types=same_size, body=HEADER.replace('Units: TSmall', 'Units: TEqual')))

    def test_matching_but_unsupported_headers(self):
        for old, new in (('Key: Word', 'Key: Byte'), ('Boolean', 'Word'), ('var Units', 'const Units')):
            altered = HEADER.replace(old, new)
            with self.subTest(altered=altered):
                self.reject(client(), owner(public=altered, body=altered))
        self.reject(client(), owner(types=TYPES.replace('string[8]', 'string[256]')))

    def test_local_shadow(self):
        self.reject(client(locals_='var Observe: Word;'), owner())
        self.reject(client(parameter='(Observe: Word)'), owner())
        local = 'function Observe(N: Word): Boolean; begin Result:=False; end;'
        self.reject(client().replace('implementation', 'implementation '+local), owner())

    def test_inside_with_scope(self):
        for field in ('Observe', 'OtherField'):
            declarations = f'type TState=record {field}: Word; end;'
            source = client('with State do begin '+CALL+'; end;',
                            declarations=declarations, locals_='var State: TState;')
            with self.subTest(field=field):
                self.reject(source, owner())
        self.reject(client('with State do '+CALL+';', declarations='type TState=record Observe: Word; end;',
                           locals_='var State: TState;'), owner())

    def test_argument_count_or_mixed_operand(self):
        for call in (CALL.replace("'unit',", ''), CALL[:-1]+",'extra')",
                     CALL.replace("'unit'", 'TextValue'), CALL.replace("'unit'", "'un'+'it'")):
            with self.subTest(call=call):
                self.reject(client(call+';', locals_='var TextValue: TSmall;'), owner())

    def test_return_value_used_in_expression(self):
        for statement in ('Ok:='+CALL+';', 'if '+CALL+' then Ok:=True;', 'Ok:=not '+CALL+';',
                          'repeat Ok:=False until '+CALL+';'):
            with self.subTest(statement=statement):
                self.reject(client(statement, locals_='var Ok: Boolean;'), owner())

    def test_excess_literal_capacity_for_each_position(self):
        for index, size in enumerate((12, 8, 8, 8)):
            args = ["'Bounds'", "'unit'", "'123'", "'123'"]
            excess = "'"+'A'*(size+1)+"'"
            args[index] = excess
            source = client('Observe(0,'+','.join(args)+');')
            with self.subTest(index=index):
                with self.assertRaises(CompatibilityError) as caught:
                    compile_client(source, owner())
                error = caught.exception
                self.assertEqual((error.path, error.code), ('Client.mpas', 'MP016'))
                self.assertIn(f'has {size+1} bytes, but capacity is {size}', error.message)
                self.assertTrue(source.splitlines()[error.line-1][error.column-1:].startswith(excess))


if __name__ == '__main__':
    unittest.main()
