import unittest

from compat.frontend import CompatibilityError, translate
from compat.string_project import StringProject


TARGET = 'STM32F767ZI'
OWNER = ('unit StatusPort; var MainStatus:DWord; absolute $2000F000; '
         'NeedTestCRC32:sbit at MainStatus.7; implementation end.')
PROBE = ('program Probe; uses StatusPort, CRCProbe; var Payload:DWord; '
         'begin if NeedTestCRC32=1 then Payload:=Check(false,true) else Payload:=Check(false,false); end.')
CHECK = 'function Check(Other,NeedTestCRC32:boolean):DWord;'
PEER = 'unit CRCProbe; '+CHECK+' implementation '+CHECK+' begin result:=0; end; end.'


class SBitPublicScopeTests(unittest.TestCase):
    def translate_probe(self, source=PROBE, owner=OWNER, peer=PEER):
        paths = ['Probe.mpas','StatusPort.mpas','CRCProbe.mpas']
        context = StringProject([source,owner,peer],paths)
        return translate(source,paths[0],target=TARGET,project_string_storage=context)[0]

    def test_import_of_routine_does_not_export_its_formals(self):
        translated = self.translate_probe()
        self.assertIn('APCReadRAMBit($2000F000, 32, 7)',translated)
        self.assertIn('Payload:=Check(false,true)',translated)

    def test_real_public_names_still_conflict(self):
        for declaration in (
            'var NeedTestCRC32:byte;', 'const NeedTestCRC32=1;',
            'type E=(NeedTestCRC32,Extra);', 'procedure NeedTestCRC32;',
        ):
            peer = 'unit CRCProbe; '+declaration+' implementation end.'
            with self.subTest(declaration=declaration), self.assertRaisesRegex(CompatibilityError,'another public declaration'):
                self.translate_probe(peer=peer)

    def test_local_formals_still_shadow_imported_bits(self):
        source = PROBE.replace('begin if', 'procedure Local(NeedTestCRC32:boolean); begin end; begin if')
        with self.assertRaisesRegex(CompatibilityError,'shadowed by a local declaration'):
            self.translate_probe(source=source)

    def test_imported_formals_also_preserve_local_bits_and_gpio_registers(self):
        source = ('program Probe; uses CRCProbe; var LocalBit:sbit at GPIOA_ODR.2; '
                  'begin LocalBit:=1; end.')
        peer = 'unit CRCProbe; procedure F(LocalBit,GPIOA_ODR:byte); implementation end.'
        self.assertIn('APCWriteGPIOBit($40020014, 2, $1)',self.translate_probe(source=source,peer=peer))


if __name__ == '__main__':
    unittest.main()
