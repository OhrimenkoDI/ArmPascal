import unittest

from compat.frontend import CompatibilityError, translate
from compat.string_project import StringProject


SIGNATURE = 'procedure Copy(var Source, Receiver:string; S,C:word);'
OWNER = ('unit LegacyCopySource; '+SIGNATURE+'implementation '+SIGNATURE+
         'var I:integer; begin Receiver[I-S+1]:=#0; end; end.')
CALL = 'Copy(FromText,ToText,StartAt-8,8);'


class LegacyCopyTests(unittest.TestCase):
    def translate_caller(self, call=CALL, uses='LegacyCopySource', owner=OWNER, extra=(), declarations=''):
        import_clause = f'uses {uses};' if uses else ''
        source = (f'program Probe;{import_clause} var FromText,ToText:string[20]; StartAt:byte; '
                  +declarations+'begin '+call+' end.')
        paths = ['Probe.mpas', 'LegacyCopySource.mpas', *(path for path, _ in extra)]
        project = StringProject([source,owner,*(text for _, text in extra)],paths)
        return translate(source, paths[0], project_string_storage=project)[0]

    def test_exact_imported_procedure_call_keeps_names_and_offset(self):
        self.assertIn(CALL,self.translate_caller())
        self.assertIn('Receiver[System.SmallInt(I-S+1)]:=System.Byte(0)',translate(OWNER)[0])

    def test_system_and_other_forms_stay_guarded(self):
        for kwargs in (
            {'uses': ''},
            {'uses': 'LegacyCopySource, UnknownUnit'},
            {'call': 'ToText:=Copy(FromText,1,2);'},
            {'call': 'System.Copy(FromText,ToText,StartAt-8,8);'},
            {'call': 'LegacyCopySource.Copy(FromText,ToText,StartAt-8,8);'},
            {'call': 'Copy(FromText,ToText,1);'},
            {'owner': OWNER.replace('S,C:word','S,C:dword')},
            {'declarations': 'procedure Copy; begin end;'},
            {'uses': 'LegacyCopySource, Other', 'extra': [('Other.mpas','unit Other;const Copy=1;implementation end.')]},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(CompatibilityError,'MP016'):
                self.translate_caller(**kwargs)

    def test_only_observed_index_stores_are_admitted(self):
        for owner in (OWNER.replace('I:integer','I:word'), OWNER.replace('I-S+1','I+S-1'),
                      OWNER.replace(']:=#0',"]:='A'")):
            with self.subTest(owner=owner), self.assertRaisesRegex(CompatibilityError,'MP001'):
                translate(owner)


if __name__ == '__main__':
    unittest.main()
