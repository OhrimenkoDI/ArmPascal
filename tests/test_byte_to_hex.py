import unittest

from compat.frontend import CompatibilityError, translate


class ByteToHexTests(unittest.TestCase):
    def test_exact_string_capacity_and_byte_pointer_argument(self):
        code,_ = translate('program Probe; var Ref:^Byte; OutputText:string[2]; '
                           'begin ByteToHex(Ref^,OutputText); end.')
        self.assertIn('OutputText:array[0..2] of System.Byte',code)
        self.assertIn('MikroByteToHex(Ref^,OutputText)',code)

    def test_short_readonly_and_untyped_destinations(self):
        for declaration,reason in (
            ('var OutputText:string[1];','2 digits'),
            ("const OutputText:string[2]='00';",'mutable'),
            ('var OutputText:Word;','string or supported field/buffer'),
        ):
            with self.subTest(declaration=declaration),self.assertRaisesRegex(CompatibilityError,reason):
                translate('program Probe; '+declaration+' begin ByteToHex(255,OutputText); end.')

    def test_unsized_destination_keeps_runtime_check(self):
        code,_ = translate('program Probe; procedure Convert(var OutputText:string); '
                           'begin ByteToHex(15,OutputText); end; begin end.')
        self.assertIn('var OutputText:array of System.Byte',code)
        self.assertIn('MikroByteToHex(15,OutputText)',code)


if __name__=='__main__':
    unittest.main()
