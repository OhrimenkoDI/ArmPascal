"""Check resolution and rejection boundaries for F767 indexed Word bit writes."""

import unittest

from compat.frontend import CompatibilityError, translate
from compat.string_project import StringProject


OWNER = ('unit Drive; type TChannel=record ControlWord,StatusWord:Word; end; '
         'var Channels:array[1..4] of TChannel; implementation end.')
SOURCE = 'program P; uses Drive; var Flags:DWord; begin Channels[1].ControlWord.8:=Flags.4; end.'


def convert(source=SOURCE, owners=(OWNER,), target='STM32F767ZI'):
    paths = ['P.mpas'] + [f'owner{i}.mpas' for i in range(len(owners))]
    project = StringProject([source, *owners], paths)
    return translate(source, paths[0], target=target, project_string_storage=project)[0]


class IndexedWordBitTests(unittest.TestCase):
    def test_literal_assignment_and_bounds(self):
        for index, bit in ((1, 0), (1, 8), (2, 8), (4, 15)):
            expression = f'Channels[{index}].ControlWord.{bit}'
            code = convert(SOURCE.replace('Channels[1].ControlWord.8', expression))
            self.assertIn(f'APCWriteRAMBit(System.LongWord(@Drive.Channels[{index}].ControlWord), 16, {bit}, '
                          'APCReadRAMBit(System.LongWord(@Flags), 32, 4))', code)

    def test_reject_unsupported_use(self):
        for expression in ('Channels[0].ControlWord.8', 'Channels[5].ControlWord.8',
                           'Channels[1+0].ControlWord.8', 'Channels[Flags].ControlWord.8',
                           'Channels[1].ControlWord.16', 'Channels[1].ControlWord.B8',
                           'Channels[1].Missing.8', 'Drive.Channels[1].ControlWord.8',
                           'Channels[1]^.ControlWord.8', 'Channels[1].Nested.ControlWord.8'):
            with self.subTest(expression=expression), self.assertRaisesRegex(CompatibilityError, 'MP022'):
                convert(SOURCE.replace('Channels[1].ControlWord.8', expression))
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(SOURCE.replace('Channels[1].ControlWord.8:=Flags.4', 'Flags.4:=Channels[1].ControlWord.8'))
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(SOURCE.replace('begin Channels', 'begin with Flags do Channels'))
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(target='STM32F401RC')

    def test_reject_storage_without_proof(self):
        for owner in (OWNER.replace('of TChannel;', 'of TChannel; absolute $2000F000;'),
                      OWNER.replace('of TChannel;', 'of TChannel; volatile;'),
                      OWNER.replace('of TChannel;', 'of TChannel; external;'),
                      OWNER.replace('of TChannel;', "of TChannel; section 'alt';"),
                      OWNER.replace('var Channels:', 'var Other:Word; threadvar Channels:'),
                      OWNER.replace('=record', '=packed record'),
                      OWNER.replace('ControlWord,StatusWord:Word', 'ControlWord:LongInt; StatusWord:Word'),
                      OWNER.replace('of TChannel;', 'of TChannel;far;'),
                      OWNER.replace('var Channels:', 'implementation var Channels:').replace('; implementation end.', '; end.'),
                      OWNER.replace('type TChannel', 'type Word=Byte; TChannel'),
                      OWNER.replace('array[1..4]', 'array[0..1,1..4]')):
            with self.subTest(owner=owner), self.assertRaisesRegex(CompatibilityError, 'MP022'):
                convert(owners=(owner,))

    def test_reject_ambiguous_names(self):
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(SOURCE.replace('uses Drive;', 'uses Drive, Other;'), (OWNER, OWNER.replace('unit Drive;', 'unit Other;')))
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(SOURCE.replace('var Flags:DWord;', 'var Flags, Channels:DWord;'))
        with self.assertRaisesRegex(CompatibilityError, 'MP013'):
            convert(SOURCE.replace('var Flags:DWord;', 'var Flags, APCWriteRAMBit:DWord;'))


if __name__ == '__main__':
    unittest.main()
