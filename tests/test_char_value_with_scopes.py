"""Check that Char value-parameter scope stops at WITH boundaries."""

import unittest

from compat.frontend import CompatibilityError, translate
from test_char_value_parameter import FUNCTION


PREFIX = ('program Probe; type TInputState=record Count:Word; end; '
          'var Stored:string[4]; N:Byte; InputState:TInputState; ')
NO_CHAR_USE = 'with InputState do begin Count:=N; end;'
BODY = "begin N:=Receive('$'); Receive(Stored[N]); Receive(#13); end."


class CharValueWithScopesTests(unittest.TestCase):
    def test_function_and_calls_keep_char_contract_outside_bounded_scope(self):
        function = FUNCTION.replace('begin ', f'begin {NO_CHAR_USE} ', 1)
        code, _ = translate(PREFIX + function + BODY)
        self.assertIn('Incoming=System.AnsiChar(36)', code)
        self.assertIn('Incoming:=System.AnsiChar(0)', code)
        self.assertIn('Stored[0]:=System.Byte(Incoming)', code)
        self.assertIn('Receive(System.AnsiChar(Stored[N]))', code)
        self.assertIn('Receive(System.AnsiChar(13))', code)

    def test_nested_with_ends_before_verified_call(self):
        scope = ('with InputState do begin if Count=0 then begin Count:=N; end; end; ')
        code, _ = translate(PREFIX + FUNCTION + BODY.replace('begin ', 'begin ' + scope, 1))
        self.assertIn('Receive(System.AnsiChar(13))', code)

    def test_parameter_references_and_calls_inside_with_stay_unverified(self):
        function = FUNCTION.replace(
            "if Incoming='$' then begin Incoming:=#0; end;",
            "with InputState do begin if Incoming='$' then begin Incoming:=#0; end; end;")
        with self.assertRaisesRegex(CompatibilityError, 'MP001|MP017'):
            translate(PREFIX + function + BODY)
        for scoped_call in ('Receive(#13);', 'Receive(Stored[N]);'):
            ctx = PREFIX + FUNCTION + 'begin with InputState do begin ' + scoped_call + ' end; end.'
            if scoped_call == 'Receive(#13);':
                with self.assertRaisesRegex(CompatibilityError, 'MP001'):
                    translate(ctx)
            else:
                code, _ = translate(ctx)
                self.assertIn('Receive(Stored[N])', code)
                self.assertNotIn('Receive(System.AnsiChar(Stored[N]))', code)

    def test_ordinary_char_variable_and_char_result_keep_prior_scope_guards(self):
        sources = (
            PREFIX + 'var Original:Char; ' + FUNCTION +
            "begin with InputState do begin Count:=N; end; Original:='X'; end.",
            PREFIX + "function MakeChar:Char; begin result:='X'; end; " +
            'begin with InputState do begin Count:=N; end; end.',
        )
        for source in sources:
            with self.subTest(source=source), self.assertRaisesRegex(CompatibilityError, 'MP017'):
                translate(source)


if __name__ == '__main__':
    unittest.main()
