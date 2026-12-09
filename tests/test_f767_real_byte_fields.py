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
