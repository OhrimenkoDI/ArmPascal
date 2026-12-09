"""Check legacy conversion lowering for direct bounded strings and Char storage."""
import unittest

from compat.frontend import CompatibilityError, translate


TARGET = 'STM32F767ZI'


class MitsubishiConversionTests(unittest.TestCase):
    def test_direct_calls_accept_legacy_char_and_string_buffers(self):
        source = ('program Probe; var Digits:array[5] of Char; Text:String[5]; N:Word; B:Byte; '
                  'begin WordToStrWithZeros(N,Digits); WordToStrWithZeros(N,Text); '
                  'B := HexToByte(Digits) xor HexToByte(Text); end.')
        output, _ = translate(source, target=TARGET)
        for buffer in ('Digits', 'Text'):
            self.assertIn(f'MikroStrings.MikroWordToStrWithZeros(N,{buffer})', output)
            self.assertIn(f'MikroStrings.MikroHexToByte({buffer})', output)

    def test_rejects_short_output_and_unsupported_buffer_arguments(self):
        cases = (
            ('WordToStrWithZeros(1,Short);', 'requires room for 5 digits'),
            ('WordToStrWithZeros(1,Long[0]);', 'requires a directly declared'),
            ('B := HexToByte(Long[0]);', 'requires a directly declared'),
            ("B := HexToByte('0F');", 'requires a directly declared'),
            ('B := HexToByte(Long,Long);', 'requires a directly declared'),
        )
        for call, reason in cases:
            source = f'program Probe; var Short:String[4]; Long:String[5]; B:Byte; begin {call} end.'
            with self.subTest(call=call), self.assertRaisesRegex(CompatibilityError, reason):
                translate(source, target=TARGET)

    def test_visible_user_routines_keep_their_own_signature(self):
        source = ('program Probe; var B:Byte; '
                  'procedure WordToStrWithZeros(A:Byte); begin end; '
                  'function HexToByte(A:Byte):Byte; begin Result:=A; end; '
                  'begin WordToStrWithZeros(1); B:=HexToByte(2); end.')
        output, _ = translate(source, target=TARGET)
        self.assertIn('begin WordToStrWithZeros(1); B:=HexToByte(2); end.', output)


if __name__ == '__main__':
    unittest.main()
