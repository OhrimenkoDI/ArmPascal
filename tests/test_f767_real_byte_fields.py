import unittest

from compat.frontend import CompatibilityError, translate
from compat.string_project import StringProject


OWNER = ('unit RecordBank; type TBank = record Channel:Real; Rest:array[0..235] of Byte; end; '
         'var State:TBank; absolute 0x2000F000; implementation end.')
CLIENT = 'program P; uses RecordBank; begin Highest(State.Channel):=7; end.'


def convert(source, owner=OWNER, target='STM32F767ZI'):
    project = StringProject([source,owner], ['Client.mpas','RecordBank.mpas'])
    return translate(source, 'Client.mpas', target=target, project_string_storage=project)[0]


class RealByteFieldTests(unittest.TestCase):
    def test_direct_byte_slots_qualify_the_fixed_record_owner(self):
        for index, selector in enumerate(('Lo','Hi','Higher','Highest')):
            with self.subTest(selector=selector):
                code = convert(CLIENT.replace('Highest',selector))
                self.assertIn(f'System.PByte(@RecordBank.State.Channel)[{index}]:=7',code)

    def test_indexed_byte_stores_require_a_bounded_case_arm(self):
        owner = ('unit uMainVar; type TBlock=record Value:Real; end; '
                 'TBlocks=array[1..4] of TBlock; '
                 'TBank=record Blocks:TBlocks; Rest:array[0..1271] of Byte; end; '
                 'var HeadMainVar:array[0..1500-1] of Byte; absolute 0x2000F000-4; '
                 'HeadMainVar32:array[0..375-1] of DWord; absolute 0x2000F000-4; '
                 'State:TBank; absolute 0x2000F000; implementation end.')
        source = ('program P; uses uMainVar; var Channel:Byte; Buf:array[0..3] of Byte; '
                  'begin case Channel of 1,2,3,4: begin '
                  'Highest(State.Blocks[Channel].Value):=Buf[0]; end; end; end.')

        def convert_indexed(text, declaration=owner):
            project = StringProject([text,declaration],['main','owner'])
            return translate(text,'main',target='STM32F767ZI',project_string_storage=project,
                             fixed_bit_record=('owner','aero15t','auto'))[0]

        self.assertIn('System.PByte(@uMainVar.State.Blocks[Channel].Value)[3]',convert_indexed(source))
        for changed, declaration in (
            (source.replace('1,2,3,4', '0,1,2,3'),owner),
            (source.replace('1,2,3,4', '1,2,3,5'),owner),
            (source.replace('case Channel', 'case Buf[0]'),owner),
            (source.replace('Highest', 'Inc(Channel); Highest'),owner),
            (source.replace('Channel:Byte', 'Channel:Word'),owner),
            (source,owner.replace('Value:Real','Value:LongInt')),
        ):
            with self.subTest(changed=changed), self.assertRaisesRegex(CompatibilityError,'MP040'):
                convert_indexed(changed,declaration)

    def test_only_unambiguous_real_fields_in_verified_dtcm(self):
        for owner,source,target in (
            (OWNER.replace('Channel:Real','Channel:Extended'),CLIENT,'STM32F767ZI'),
            (OWNER.replace('absolute 0x2000F000;',''),CLIENT,'STM32F767ZI'),
            (OWNER.replace('0x2000F000','0x20020000'),CLIENT,'STM32F767ZI'),
            (OWNER,CLIENT.replace('begin ','var RecordBank:Byte; begin '),'STM32F767ZI'),
            (OWNER,CLIENT,'STM32F401RC'),
        ):
            with self.subTest(owner=owner,source=source,target=target),self.assertRaisesRegex(CompatibilityError,'MP040'):
                convert(source,owner,target)


if __name__ == '__main__':
    unittest.main()
