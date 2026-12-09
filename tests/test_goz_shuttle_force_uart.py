"""Verify the fixed ForceUARTBit branch with its two exact overlay assignments."""

import unittest

from compat.frontend import CompatibilityError, translate
from compat.string_project import StringProject
from test_goz_shuttle_force_lift import CONSUMER, WITH


ALIASES = ('InpUARTPhys:DWord; absolute 0x2000F024; '
           'InpUARTMask:DWord; absolute 0x2000F02C; InpUARTUser:DWord; absolute 0x2000F030; ')
OWNER = ('unit uPerf; var MainStatus:DWord; absolute 0x2000F000; ' + ALIASES +
         'ForceUARTBit:sbit at MainStatus.21; implementation end.')
STORES = ('if bval=1 then begin ForceUARTBit:=1; InpUARTMask:=0; InpUARTUser:=InpUARTPhys; '
          'end else begin ForceUARTBit:=0; end; exit;')
BODY = WITH + ' ' + STORES


def convert(*, body=BODY, owner=OWNER, consumer=CONSUMER, enabled=True, extra=None):
    source = consumer.format(body=body)
    path, owner_path = 'uTranslate.mpas', 'uPerf.mpas'
    sources, paths = ([source, owner, extra], [path, owner_path, 'Other.mpas']) if extra else ([source, owner], [path, owner_path])
    project = StringProject(sources, paths)
    return translate(source, path, target='STM32F767ZI', project_string_storage=project,
                     shuttle_fixed_sbits=enabled)


class ShuttleForceUARTTests(unittest.TestCase):
    def test_exact_stores_and_side_effects(self):
        code, result = convert()
        operations = ['APCWriteRAMBit($2000F000, 32, 21, $1)', 'InpUARTMask:=0;',
                      'InpUARTUser:=InpUARTPhys;', 'APCWriteRAMBit($2000F000, 32, 21, $0)']
        offsets = [code.index(operation) for operation in operations]
        self.assertEqual(offsets, sorted(offsets))
        self.assertTrue(result['requiresRAMBits'])
        self.assertFalse(result['requiresGPIO'])

    def test_output_branch_copies_outprog_and_preserves_order(self):
        owner = ('unit uPerf; var MainStatus:DWord; absolute 0x2000F000; '
                 'OutProg:DWord; absolute 0x2000F018; OutMask:DWord; absolute 0x2000F01C; '
                 'OutUser:DWord; absolute 0x2000F020; OutPhys:DWord; absolute 0x2000F014; '
                 'ForceOutBit:sbit at MainStatus.20; implementation end.')
        body = (BODY.replace('ForceUARTBit', 'ForceOutBit').replace('InpUARTMask', 'OutMask')
                .replace('InpUARTPhys', 'OutProg').replace('InpUARTUser', 'OutUser'))
        code, result = convert(body=body, owner=owner)
        operations = ['APCWriteRAMBit($2000F000, 32, 20, $1)', 'OutMask:=0;',
                      'OutUser:=OutProg;', 'APCWriteRAMBit($2000F000, 32, 20, $0)']
        offsets = [code.index(operation) for operation in operations]
        self.assertEqual(offsets, sorted(offsets))
        self.assertTrue(result['requiresRAMBits'])
        self.assertFalse(result['requiresGPIO'])
        for changed in (body.replace('OutUser:=OutProg', 'OutUser:=OutPhys'),
                        body.replace('OutMask:=0; OutUser:=OutProg;', 'OutUser:=OutProg; OutMask:=0;')):
            with self.subTest(body=changed), self.assertRaisesRegex(CompatibilityError, 'MP022'):
                convert(body=changed, owner=owner)
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(body=body, owner=owner, enabled=False)
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(body=body, owner=owner, consumer=CONSUMER.replace('uses uPerf;', 'uses uPerf, Other;'),
                    extra='unit Other; var OutProg:DWord; implementation end.')

    def test_input_branch_copies_inpphys_and_preserves_order(self):
        owner = ('unit uPerf; var MainStatus:DWord; absolute 0x2000F000; '
                 'InpPhys:DWord; absolute 0x2000F004; InpProg:DWord; absolute 0x2000F008; '
                 'InpMask:DWord; absolute 0x2000F00C; InpUser:DWord; absolute 0x2000F010; '
                 'ForceInpBit:sbit at MainStatus.19; implementation end.')
        body = (BODY.replace('ForceUARTBit', 'ForceInpBit').replace('InpUARTMask', 'InpMask')
                .replace('InpUARTPhys', 'InpPhys').replace('InpUARTUser', 'InpUser'))
        code, result = convert(body=body, owner=owner)
        operations = ['APCWriteRAMBit($2000F000, 32, 19, $1)', 'InpMask:=0;',
                      'InpUser:=InpPhys;', 'APCWriteRAMBit($2000F000, 32, 19, $0)']
        offsets = [code.index(operation) for operation in operations]
        self.assertEqual(offsets, sorted(offsets))
        self.assertTrue(result['requiresRAMBits'])
        self.assertFalse(result['requiresGPIO'])
        for changed in (body.replace('InpUser:=InpPhys', 'InpUser:=InpProg'),
                        body.replace('InpMask:=0; InpUser:=InpPhys;', 'InpUser:=InpPhys; InpMask:=0;')):
            with self.subTest(body=changed), self.assertRaisesRegex(CompatibilityError, 'MP022'):
                convert(body=changed, owner=owner)
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(body=body, owner=owner, enabled=False)
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(body=body, owner=owner, consumer=CONSUMER.replace('uses uPerf;', 'uses uPerf, Other;'),
                    extra='unit Other; var InpPhys:DWord; implementation end.')

    def test_an_imported_record_field_does_not_shadow_the_bare_alias(self):
        code, result = convert(consumer=CONSUMER.replace('uses uPerf;', 'uses uPerf, Other;'),
                               extra='unit Other; type T=record InpUARTPhys:DWord; end; implementation end.')
        self.assertIn('InpUARTUser:=InpUARTPhys;', code)
        self.assertTrue(result['requiresRAMBits'])

    def test_excludes_other_bits_and_other_modules(self):
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(enabled=False)
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(consumer=CONSUMER.replace('unit uTranslate;', 'unit uMainCycle;'))
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(owner=OWNER.replace('MainStatus.21', 'MainStatus.22'))
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(owner=OWNER.replace('InpUARTMask:', 'MissingMask:'))

    def test_rejects_context_changes_and_shadowed_fields(self):
        bodies = [BODY.replace('InpUARTMask:=0;', ''), BODY.replace('InpUARTUser:=InpUARTPhys', 'InpUARTPhys:=InpUARTUser'),
                  BODY.replace('ForceUARTBit:=0', 'ForceUARTBit:=1'), 'if ForceUARTBit=0 then exit; '+BODY,
                  'with ScopeProbe do begin '+STORES+' end;']
        for body in bodies:
            with self.subTest(body=body), self.assertRaisesRegex(CompatibilityError, 'MP022'):
                convert(body=body)
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(consumer=CONSUMER.replace('var ScopeProbe:TScopeProbe;', 'var ScopeProbe:TScopeProbe; InpUARTMask:DWord;'))
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(consumer=CONSUMER.replace('uses uPerf;', 'uses uPerf, Other;'),
                    extra='unit Other; var InpUARTPhys:DWord; implementation end.')


if __name__ == '__main__':
    unittest.main()
