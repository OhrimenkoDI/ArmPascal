"""VAR literal wrappers require calls outside proved bounded WITH scopes."""

import unittest

from compat.frontend import CompatibilityError, translate
from compat.string_project import StringProject
from test_var_string_literal import BODY, HEADER


CALL = "if Match(5,'EHLO!',InputText) then Flag:=1;"
WITH = 'with ScopeProbe do begin if Count=0 then begin Count:=64; end; end; '


def convert(code=WITH+CALL, callee=BODY):
    caller = ('program Probe; uses Checks; type TScope=record Count:Word; end; '
              'var ScopeProbe:TScope; InputText:string[8]; Flag:Byte; begin '+code+' end.')
    owner = ('unit Checks; '+HEADER+'implementation type TScope=record Count:Word; end; '
             'var ScopeProbe:TScope; '+HEADER+callee+'end.')
    paths = ['Probe.mpas', 'Checks.mpas']
    context = StringProject([caller, owner], paths)
    return translate(caller, paths[0], project_string_storage=context, project_routines=['match'])[0]


class VarStringLiteralWithScopeTests(unittest.TestCase):
    def test_outside_named_with_keeps_exact_capacity_and_reuses_wrapper(self):
        code = convert(WITH+CALL+CALL)
        self.assertIn('var Buffer: array[0..5] of System.Byte', code)
        self.assertEqual(code.count('function __APCStringLiteral'), 1)
        self.assertEqual(code.count("if __APCStringLiteral0(5,'EHLO!',InputText)"), 2)

    def test_inside_with_and_unbounded_with_keep_guard(self):
        forms = ('with ScopeProbe do begin '+CALL+' end;', 'with ScopeProbe do Count:=64; '+CALL)
        for form in forms:
            with self.subTest(form=form), self.assertRaisesRegex(CompatibilityError, 'MP001|MP021'):
                convert(form)

    def test_callee_with_bounds_and_address_escape_keep_guard(self):
        invalid = (BODY.replace('begin ', 'begin '+WITH, 1),
                   'begin Saved:=@FirstText[0]; result:=true; end;',
                   'begin result:=FirstText[6]=0; end;')
        for body in invalid:
            with self.subTest(body=body), self.assertRaisesRegex(CompatibilityError, 'MP016.*bounded accesses'):
                convert(callee=body)


if __name__ == '__main__':
    unittest.main()
