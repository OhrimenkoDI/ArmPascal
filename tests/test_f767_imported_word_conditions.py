import unittest

from compat.frontend import CompatibilityError, translate
from compat.string_project import StringProject


OWNER = ('unit TimerBank; var Countdown:Word; Flags:DWord; absolute 0x2000F000; '
         'Elapsed:sbit at Flags.8; implementation end.')
CLIENT = 'program P; uses TimerBank; begin Elapsed:=(Countdown = 0); end.'


def convert(source, owner):
    project = StringProject([source,owner], ['Client.mpas','TimerBank.mpas'])
    return translate(source, 'Client.mpas', target='STM32F767ZI', project_string_storage=project)[0]


class ImportedWordConditionTests(unittest.TestCase):
    def test_imported_word_qualifies_its_owner_for_fixed_ram_bit(self):
        for operator in ('=', '>'):
            with self.subTest(operator=operator):
                source = CLIENT.replace('= 0',operator+' 0')
                self.assertIn(f'APCWriteRAMBit($2000F000, 32, 8, System.Ord(TimerBank.Countdown {operator} 0))',
                              convert(source,OWNER))

    def test_invalid_shapes_keep_diagnostics(self):
        for owner,source in (
            (OWNER.replace('Countdown:Word','Countdown:Integer'),CLIENT),
            (OWNER.replace('Countdown:Word;','Countdown:Word; absolute 0x2000F004;'),CLIENT),
            (OWNER,CLIENT.replace('= 0','= 1')),
            (OWNER,CLIENT.replace('= 0','<> 0')),
            (OWNER,CLIENT.replace('begin ','var TimerBank:Byte; begin ')),
        ):
            with self.subTest(owner=owner,source=source), self.assertRaisesRegex(CompatibilityError,'MP022'):
                convert(source,owner)


if __name__ == '__main__':
    unittest.main()
