"""Client-side translation of an imported named constant passed by reference."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from compat.frontend import CompatibilityError, translate
from compat.string_project import StringProject
from compat.strings import project_symbols

MARKER = '__APCConstRef'
SIGNATURE = 'function Observe(var InputText: string[80]; var VersionText: string[80]): Boolean;'
VALUES = """unit Values;
const Origin = 'Rel-001';
implementation
end.
"""
MEASURE = f"""unit Measure;
var Saved: array[0..9] of DWord;
{SIGNATURE}
implementation
procedure Collect(var Text: string[80]; Token: DWord; Status: Byte);
var I: Word;
begin
  Saved[0]:=strlen(Text);
  for I:=0 to strlen(Text)-1 do Saved[1+I]:=Text[I];
end;
{SIGNATURE}
begin
  Collect(VersionText, 0, 0);
  InputText[0]:='Z';
  Result:=True;
end;
end.
"""
CLIENT = """unit Client;
uses Values, Measure;
procedure RunProbe;
implementation
const Version=Origin;
var Buf:string[80];
procedure RunProbe;
begin
  Buf:='ABC'+Version;
  if Observe(Buf,Version) then Saved[8]:=1;
  Saved[9]:=Buf[0];
end;
end.
"""


def project_code(sources, *, client_only):
    paths = [source.split()[1].rstrip(';')+'.mpas' for source in sources]
    project = StringProject(sources, paths)
    routines, strings, types, records, chars = project_symbols(sources, paths, with_char_types=True)
    return {path: translate(source, path, target='STM32H743VI', project_string_storage=project,
                            project_routines=routines, project_strings=strings, project_string_types=types,
                            project_records=records, project_char_types=chars)[0]
            for path, source in zip(paths, sources) if not client_only or path == 'Client.mpas'}


def translated(client=CLIENT, measure=MEASURE, values=VALUES, extra=()):
    # An unrelated error translating a modified callee would not prove
    # that the caller rejected the unsafe reference.
    return project_code([values, measure, *extra, client], client_only=True)['Client.mpas']


class ImportedConstantRefTests(unittest.TestCase):
    def reject(self, **changes):
        try:
            code = translated(**changes)
        except CompatibilityError as error:
            self.assertIn(error.code, ('MP001', 'MP016'), str(error))
            self.assertEqual(error.path, 'Client.mpas')
        else:
            self.assertNotIn(MARKER.lower(), code.lower())

    def test_control_read_only_relay_allows_writable_first_argument(self):
        code = translated()
        self.assertIn(MARKER, code)
        self.assertNotIn('Observe(Buf,Version)', code)

    def test_with_and_without_concat_in_either_module_order(self):
        for caller in (CLIENT, CLIENT.replace("'ABC'+Version", "'ABC'")):
            for order in ((VALUES, MEASURE, caller), (caller, MEASURE, VALUES)):
                with self.subTest(concat="'ABC'+" in caller, client_first=order[0] == caller):
                    outputs = project_code(order, client_only=False)
                    self.assertEqual(len(outputs), 3)
                    self.assertEqual([path for path, code in outputs.items() if MARKER in code],
                                     ['Client.mpas'])

    def test_collision_with_generated_pointer_name(self):
        client = CLIENT.replace('var Buf:', 'var __apcConstRef0Ptr: Byte; Buf:')
        code = translated(client=client)
        self.assertIn(MARKER+'1Ptr(@'+MARKER+'1)^', code)
        self.assertNotIn(MARKER+'0Ptr(@', code)

    def test_direct_and_forwarded_writes(self):
        for name, anchor in (('VersionText', 'Result:=True;'), ('Text', 'Saved[0]:=strlen(Text);')):
            for statement in ("{0}[0]:='A';", "{0}:='ABC';", 'Inc({0}[0]);',
                              'FillChar({0}, 3, 0);', 'Inc({0}[1], 2);'):
                write = statement.format(name)
                with self.subTest(write=write):
                    self.reject(measure=MEASURE.replace(anchor, write+' '+anchor))

    def test_direct_and_forwarded_address_escape(self):
        for name, anchor in (('VersionText', 'Result:=True;'), ('Text', 'Saved[0]:=strlen(Text);')):
            for expression in ('@'+name, '@'+name+'[0]', 'Addr('+name+'[1])'):
                source = MEASURE.replace('var Saved:', 'var Escaped: Pointer; Saved:')
                source = source.replace(anchor, 'Escaped:='+expression+'; '+anchor)
                with self.subTest(expression=expression):
                    self.reject(measure=source)

    def test_handoff_to_mutating_procedure(self):
        helper = "procedure Mutate(var S: string[80]); begin S[0]:='X'; end;"
        source = MEASURE.replace('implementation', 'implementation\n'+helper)
        self.reject(measure=source.replace('Result:=True;', 'Mutate(VersionText); Result:=True;'))
        self.reject(measure=source.replace('Saved[0]:=', 'Mutate(Text); Saved[0]:='))

    def test_ambiguous_function_owner_in_both_import_orders(self):
        other = MEASURE.replace('unit Measure;', 'unit Another;').replace('Saved', 'OtherSaved')
        for units in ('Measure, Another', 'Another, Measure'):
            with self.subTest(units=units):
                self.reject(client=CLIENT.replace('Values, Measure', 'Values, '+units), extra=(other,))

    def test_unknown_or_shadowed_strlen_cannot_prove_read_only(self):
        other = ('unit Helpers; function strlen(var S: string[80]): Word; implementation '
                 "function strlen(var S: string[80]): Word; begin S[0]:='X'; Result:=0; end; end.")
        measure = MEASURE.replace('unit Measure;', 'unit Measure; uses Helpers;')
        self.reject(measure=measure, extra=(other,))
        self.reject(measure=measure)

    def test_private_or_ambiguous_constant(self):
        other = VALUES.replace('unit Values;', 'unit Another;')
        self.reject(client=CLIENT.replace('Values, Measure', 'Values, Another, Measure'), extra=(other,))
        self.reject(values=VALUES.replace('implementation', '').replace('const', 'implementation const'))

    def test_private_function_or_missing_definition(self):
        self.reject(measure=MEASURE.replace(SIGNATURE, '', 1))
        self.reject(measure=MEASURE.rsplit(SIGNATURE, 1)[0]+'end.')

    def test_unmatched_interface_and_implementation(self):
        for old, new in (('VersionText: string[80]', 'VersionText: string[79]'),
                         ('InputText: string[80]', 'InputText: string[81]'),
                         ('var VersionText', 'const VersionText'), ('Boolean', 'Word')):
            altered = SIGNATURE.replace(old, new)
            for public in (True, False):
                source = (MEASURE.replace(SIGNATURE, altered, 1) if public else
                          altered.join(MEASURE.rsplit(SIGNATURE, 1)))
                with self.subTest(new=new, public=public):
                    self.reject(measure=source)

    def test_local_shadow_of_constant_or_callee(self):
        for name in ('Version', 'Observe'):
            client = CLIENT.replace('procedure RunProbe;\nbegin', f'procedure RunProbe;\nvar {name}: Word;\nbegin')
            with self.subTest(name=name):
                self.reject(client=client)

    def test_enum_member_shadows_binding(self):
        for name in ('Version', 'Observe'):
            client = CLIENT.replace('procedure RunProbe;\nbegin',
                                    f'procedure RunProbe;\ntype Traits=(First,{name},Last);\nbegin')
            for variant in (client, client.replace("'ABC'+Version", "'ABC'")):
                with self.subTest(name=name, concat="'ABC'+" in variant):
                    self.reject(client=variant)
        self.reject(client=CLIENT.replace('const Version=', 'type Traits=(First,Origin,Last); const Version='))
        self.reject(measure=MEASURE.replace('var Saved:', 'type Traits=(First,strlen,Last); var Saved:'))

    def test_first_argument_and_relay_must_use_the_expected_capacity(self):
        self.reject(client=CLIENT.replace('Buf:string[80]', 'Buf:string[79]'))
        self.reject(measure=MEASURE.replace('Collect(var Text: string[80]', 'Collect(var Text: string[79]'))
        self.reject(client=CLIENT.replace('Observe(Buf,Version)', 'Observe(Version,Version)'))

    def test_second_argument_capacity_is_checked_independently(self):
        # The concatenation has room even for 81 bytes plus its prefix.
        client = CLIENT.replace('Buf:string[80];', 'Buf:string[80]; Preview:string[96];')
        client = client.replace("Buf:='ABC'+Version;", "Preview:='ABC'+Version; Buf:='ABC';")
        exact = VALUES.replace('Rel-001', 'a'*80)
        excess = VALUES.replace('Rel-001', 'a'*81)
        self.assertIn(MARKER, translated(client=client, values=exact))
        with self.assertRaises(CompatibilityError) as caught:
            translated(client=client, values=excess)
        self.assertEqual(caught.exception.code, 'MP016')
        self.assertEqual(caught.exception.path, 'Client.mpas')
        self.assertIn('81 bytes', caught.exception.message)
        self.assertIn('capacity is 80', caught.exception.message)
        self.assertIn('Observe(', client.splitlines()[caught.exception.line-1])


if __name__ == '__main__':
    unittest.main()
