import unittest

from compat.frontend import CompatibilityError, translate


TARGET, LIBRARY = 'STM32F767ZI', 'systick-f767'
DECLARATIONS = 'type TState=record Count:DWord; end; var State:TState; Value:DWord; '


class RuntimeLibraryScopeTests(unittest.TestCase):
    def convert(self, body, declarations=DECLARATIONS):
        return translate('program Probe; '+declarations+body,target=TARGET,libraries=(LIBRARY,))[0]

    def test_reads_outside_named_label_and_structured_with(self):
        code = self.convert('label Finished; begin Value:=STK_VAL; with State do begin '
                            'case Count of 0: begin Count:=1; end; else Count:=2; end; '
                            'end; goto Finished; Finished: Value:=STK_VAL; end.')
        self.assertIn('label Finished;',code)
        self.assertIn('with State do begin',code)
        self.assertEqual(code.count('Value:=APCSysTickReadVal'),2)

    def test_reject_ambiguous_names_and_unverified_scopes(self):
        for body,reason in (
            ('label STK_VAL; begin Value:=STK_VAL; end.','Label shadows'),
            ('label Done, STK_VAL; begin Value:=STK_VAL; end.','Label shadows'),
            ('label 10; begin Value:=STK_VAL; end.','named labels'),
            ('begin with State do begin Count:=STK_VAL; end; end.','shadowed inside WITH'),
            ('begin with STK_VAL do begin Count:=0; end; end.','shadowed inside WITH'),
            ('begin Value:=STK_VAL; with State do Count:=0; end.','structured WITH'),
            ('begin Value:=STK_VAL; with State^ do begin Count:=0; end; end.','structured WITH'),
        ):
            with self.subTest(body=body),self.assertRaisesRegex(CompatibilityError,'MP023.*'+reason):
                self.convert(body)

    def test_existing_field_and_class_guards_remain(self):
        for declarations in (DECLARATIONS.replace('Count:DWord','STK_VAL:DWord'),
                             DECLARATIONS.replace('record','class')):
            with self.subTest(declarations=declarations),self.assertRaisesRegex(CompatibilityError,'MP023'):
                self.convert('begin Value:=STK_VAL; end.',declarations)


if __name__=='__main__':
    unittest.main()
