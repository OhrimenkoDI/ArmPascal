"""Check resolution and rejection boundaries for F767 indexed Word bits."""

import unittest

from compat.frontend import CompatibilityError, translate
from compat.string_project import StringProject


OWNER = ('unit Drive; type TChannel=record ControlWord,StatusWord:Word; end; '
         'var Channels:array[1..4] of TChannel; implementation end.')
SOURCE = 'program P; uses Drive; var Flags:DWord; begin Channels[1].ControlWord.8:=Flags.4; end.'
NAMED_OWNER = OWNER.replace('type TChannel', 'const ReadyBit=4; EnableBit=$0F; type TChannel')
NAMED_SOURCE = ('program P; uses Drive; var Flags:DWord; begin '
                'Flags.4:=Channels[1].StatusWord.ReadyBit; '
                'Channels[4].ControlWord.EnableBit:=not Flags.5; end.')


def convert(source=SOURCE, owners=(OWNER,), target='STM32F767ZI', scope=None):
    paths = ['P.mpas'] + [f'owner{i}.mpas' for i in range(len(owners))]
    project = StringProject([source, *owners], paths)
    return translate(source, paths[0], target=target, project_string_storage=project, approved_with=scope)[0]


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


class NamedWordBitTests(unittest.TestCase):
    def test_reads_writes_and_direct_comparison_in_declaring_unit(self):
        owner = NAMED_OWNER.replace('implementation end.',
            'procedure Check; implementation procedure Check; begin '
            'if Channels[1].StatusWord.ReadyBit=1 then Channels[1].ControlWord.EnableBit:=0; end; end.')
        code = convert(NAMED_SOURCE, (owner,))
        self.assertIn('APCReadRAMBit(System.LongWord(@Drive.Channels[1].StatusWord), 16, 4)', code)
        self.assertIn('APCWriteRAMBit(System.LongWord(@Drive.Channels[4].ControlWord), 16, 15,', code)
        local = StringProject([owner], ['Drive.mpas'])
        code = translate(owner, 'Drive.mpas', target='STM32F767ZI', project_string_storage=local)[0]
        self.assertIn('APCReadRAMBit(System.LongWord(@Channels[1].StatusWord), 16, 4)', code)
        self.assertIn('APCWriteRAMBit(System.LongWord(@Channels[1].ControlWord), 16, 15,', code)

    def test_requires_direct_public_untyped_integer_literal(self):
        for declaration in ('ReadyBit=16;', 'ReadyBit:Word=4;', 'Other=4; ReadyBit=Other;',
                            'ReadyBit=2+2;', 'ReadyBit=-1;', 'ReadyBit=4.0;', "ReadyBit='4';", ''):
            with self.subTest(declaration=declaration), self.assertRaisesRegex(CompatibilityError, 'MP022'):
                convert(NAMED_SOURCE, (NAMED_OWNER.replace('ReadyBit=4;', declaration),))
        private = NAMED_OWNER.replace('ReadyBit=4;', '').replace('implementation end.', 'implementation const ReadyBit=4; end.')
        owner_shadow = NAMED_OWNER.replace('implementation end.',
            'procedure Shadow; implementation procedure Shadow; var ReadyBit:Word; begin end; end.')
        plain_use = NAMED_OWNER.replace('implementation end.',
            'procedure Check; implementation procedure Check; begin if ReadyBit=1 then begin end; end; end.')
        for owner in (private, owner_shadow, plain_use):
            with self.subTest(owner=owner), self.assertRaisesRegex(CompatibilityError, 'MP022'):
                convert(NAMED_SOURCE, (owner,))

    def test_requires_direct_owner_and_in_bounds_literal_index(self):
        for name in ('Channels[0]', 'Channels[5]', 'Channels[Flags]', 'Drive.Channels[1]'):
            with self.subTest(name=name), self.assertRaisesRegex(CompatibilityError, 'MP022'):
                convert(NAMED_SOURCE.replace('Channels[1]', name), (NAMED_OWNER,))
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(NAMED_SOURCE.replace('var Flags', 'var ReadyBit:Word; Flags'), (NAMED_OWNER,))
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(NAMED_SOURCE.replace('uses Drive', 'uses Drive, Other'), (
                NAMED_OWNER, 'unit Other; const ReadyBit=5; implementation end.'))

    def test_preserves_normal_nested_record_fields(self):
        owner = OWNER.replace('TChannel=record ControlWord,StatusWord:Word; end;',
            'TInner=record ReadyBit:Word; end; TChannel=record ControlWord:Word; StatusWord:TInner; end;')
        source = 'program P; uses Drive; var Value:Word; begin Value:=Channels[1].StatusWord.ReadyBit; end.'
        code = convert(source, (owner,))
        self.assertIn('Channels[1].StatusWord.ReadyBit', code)
        self.assertNotIn('APCReadRAMBit', code)


class IndexedWordOperandTests(unittest.TestCase):
    SOURCE = ('program P; uses Drive; var Flags:DWord; Online:sbit at Flags.3; '
              'begin Online:=(Channels[1].StatusWord = 0); end.')

    def test_literal_array_element_in_checked_predicate(self):
        for index in (1, 2, 4):
            code = convert(self.SOURCE.replace('[1]', f'[{index}]'), scope={})
            self.assertIn(f'Drive.Channels[{index}].StatusWord = $0',code)

    def test_rejects_dynamic_index_unproven_layout_and_unchecked_context(self):
        for operand in ('Channels[0].StatusWord', 'Channels[5].StatusWord',
                        'Channels[1+0].StatusWord', 'Channels[Flags].StatusWord',
                        'Channels[1].Other', 'Drive.Channels[1].StatusWord'):
            with self.subTest(operand=operand), self.assertRaisesRegex(CompatibilityError, 'MP022'):
                convert(self.SOURCE.replace('Channels[1].StatusWord',operand),scope={})
        for owner in (OWNER.replace('of TChannel;', 'of TChannel; absolute $2000F000;'),
                      OWNER.replace('=record', '=packed record'),
                      OWNER.replace('ControlWord,StatusWord:Word', 'ControlWord,StatusWord:DWord')):
            with self.subTest(owner=owner), self.assertRaisesRegex(CompatibilityError, 'MP022'):
                convert(self.SOURCE,owners=(owner,),scope={})
        with self.assertRaisesRegex(CompatibilityError,'MP022'):
            convert(self.SOURCE)


if __name__ == '__main__':
    unittest.main()
