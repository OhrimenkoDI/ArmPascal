import unittest

from compat.frontend import CompatibilityError, translate
from compat.string_copy import visible_copy_calls
from compat.string_project import Storage, StringProject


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

    def test_call_before_and_after_a_verified_with(self):
        declarations = ('type TState=record Num:word; end; TTag=record Text:string[4]; end; '
                        'var State:TState; Tag:TTag; ')
        with_block = 'with State do begin Num:=3; end;'
        self.assertIn(CALL+with_block+CALL,
                      self.translate_caller(call=CALL+with_block+CALL,declarations=declarations))

    def test_only_calls_outside_the_lexical_with_scope_are_resolved(self):
        header = 'program Probe; uses LegacyCopySource; var FromText,ToText:string[20]; StartAt:byte; begin '
        source = (header+CALL+'with State do begin if Enabled then begin '+CALL+
                  ' end; end;'+CALL+' end.')
        project = StringProject([source,OWNER],['Probe.mpas','LegacyCopySource.mpas'])
        caller = project.modules[0]
        locations = [i+1 for i,key in enumerate(caller.keys) if key=='copy']
        self.assertEqual(len(locations),3)
        buffers = {name:Storage(20) for name in ('fromtext','totext')}
        self.assertEqual(visible_copy_calls(caller,project,buffers),{locations[0],locations[2]})

    def test_uncertain_with_scope_and_multiple_copy_owners_stay_guarded(self):
        declarations = 'type TState=record Num:word; end; var State:TState; '
        with self.assertRaisesRegex(CompatibilityError,'MP016'):
            self.translate_caller(call='with State do Num:=3;'+CALL,declarations=declarations)
        with self.assertRaisesRegex(CompatibilityError,'MP016'):
            self.translate_caller(call='with State do begin Num:=3; end;'+CALL,
                                  uses='LegacyCopySource, Other',declarations=declarations,
                                  extra=[('Other.mpas',OWNER.replace('LegacyCopySource','Other'))])

    def test_copy_index_uses_the_declarations_of_its_own_routine(self):
        owner = OWNER.replace('implementation ', 'implementation '
                              'procedure Unrelated(S:Byte); var I:Byte; begin I:=S; end; ')
        self.assertIn('Receiver[System.SmallInt(I-S+1)]:=System.Byte(0)', translate(owner)[0])
        wrong_local = owner.replace('var I:integer', 'var I:word')
        with self.assertRaisesRegex(CompatibilityError, 'MP001'):
            translate(wrong_local)

    def test_only_observed_index_stores_are_admitted(self):
        for owner in (OWNER.replace('I:integer','I:word'), OWNER.replace('I-S+1','I+S-1'),
                      OWNER.replace(']:=#0',"]:='A'")):
            with self.subTest(owner=owner), self.assertRaisesRegex(CompatibilityError,'MP001'):
                translate(owner)


if __name__ == '__main__':
    unittest.main()
