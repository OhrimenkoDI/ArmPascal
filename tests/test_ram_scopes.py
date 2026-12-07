import unittest
from compat.frontend import translate,CompatibilityError


class RAMScopeTests(unittest.TestCase):
    def convert(self,text):return translate(text,target='STM32F401CC')[0]
    def test_shadowed_widths_and_siblings(self):
        code=self.convert('program P;var V:byte;procedure Q(V:word);begin V.15:=1;end;'
                          'procedure R;var V:longint;begin V.31:=1;end;begin V.7:=1;end.')
        for width,bit in [(16,15),(32,31),(8,7)]:
            self.assertIn(f'APCWriteRAMBit(System.LongWord(@V), {width}, {bit}, $1)',code)

    def test_parameters_and_unit_prototypes(self):
        code=self.convert('unit U;procedure Q(var V:word;B:byte);var V:byte;implementation '
            'procedure Q(var V:word;B:byte);var L:longint;begin V.15:=B;L.31:=V.0;end;end.')
        self.assertIn('@V), 16, 15, B)',code)
        self.assertIn('@L), 32, 31, APCReadRAMBit(System.LongWord(@V), 16, 0))',code)

    def test_block_boundaries_and_field_names(self):
        code=self.convert('program P;type T=record V:word;end;var V:byte;R:T;'
            'procedure Q;var V:word;begin case V of 0:begin V.15:=1;end;end;'
            'repeat V.0:=1;until V.0=1;end;'
            'procedure S;begin V.7:=1;end;begin V.7:=0;end.')
        self.assertIn('@V), 16, 15, $1)',code)
        self.assertIn('@V), 8, 7, $1)',code)
        self.assertIn('@V), 8, 7, $0)',code)

    def test_global_after_routine_and_function_body(self):
        code=self.convert('program P;procedure Q;begin end;var V:word;'
            'function F(P:word):word;var T:word;begin T:=P.0;Result:=T;end;'
            'begin V.15:=1;end.')
        self.assertIn('@P), 16, 0)',code)
        self.assertIn('@V), 16, 15, $1)',code)

    def test_out_of_scope_and_wrong_width_rejected(self):
        sources=[
            'program P;procedure Q;var V:word;begin V.0:=1;end;begin V.0:=1;end.',
            'program P;procedure Q(V:word);begin end;procedure R;begin V.0:=1;end;begin end.',
            'program P;var V:byte;procedure Q(V:word);begin V.15:=1;end;begin V.15:=1;end.',
            'program P;var V:word;procedure Q(V:byte);begin V.15:=1;end;begin end.',
            'program P;var V:word;procedure Q;const V=1;begin V.0:=1;end;begin end.',
            'program P;procedure Q;begin V.0:=1;end;var V:word;begin end.',
            'program P;procedure Q(V:word);var V:word;begin V.0:=1;end;begin end.',
            'program P;var V:word;procedure Q;type V=word;begin V.0:=1;end;begin end.',
            'program P;var V:word;procedure Q(const V:word);begin V.0:=1;end;begin end.',
            'program P;procedure Q(out V:word);begin V.0:=1;end;begin end.',
            'program P;procedure Q(constref V:word);var X:word;begin X:=V.0;end;begin end.',
            'program P;type T=word;procedure Q(V:T);begin V.0:=1;end;begin end.',
            'program P;procedure Q(V:word=0);begin V.0:=1;end;begin end.',
        ]
        for source in sources:
            with self.subTest(source=source),self.assertRaises(CompatibilityError) as c:self.convert(source)
            self.assertEqual(c.exception.code,'MP022')

    def test_complex_scopes_keep_guard(self):
        for declaration in [
            'procedure Q;var V:word;procedure Nested;begin V.0:=1;end;begin end;',
            'procedure Q;forward;',
            'type Fn=procedure(V:word);',
            'procedure T.Q;begin end;',
        ]:
            with self.subTest(declaration=declaration),self.assertRaises(CompatibilityError) as c:
                self.convert('program P;var V:word;'+declaration+'begin V.0:=1;end.')
            self.assertEqual(c.exception.code,'MP022')

    def test_unverified_interrupt_context_is_still_rejected(self):
        with self.assertRaises(CompatibilityError) as c:
            self.convert('unit U;implementation procedure Q;iv IVT_INT_TIM2;ics ICS_OFF;'
                         'var V:word;begin V.0:=1;end;end.')
        self.assertEqual(c.exception.code,'MP004')


if __name__=='__main__':unittest.main()
