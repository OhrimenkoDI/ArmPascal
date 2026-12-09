"""Check only the verified Shuttle JOG flag stores outside bounded WITH."""

import unittest

from compat.frontend import CompatibilityError, translate
from compat.string_project import StringProject


OWNER = ('unit uPerf; var MainStatus:DWord; absolute 0x2000F000; '
         'sJOGLIFTBit:sbit at MainStatus.17; implementation end.')
DECLARATIONS = '''type TJogProbe = record
  TOM:Byte;
  SetMotorSpeed:Word;
  SetAccDec, SetTravDis:DWord;
  SelPosDir, StateOk:Byte;
end;
var JOGposition:TJogProbe;'''
BODY = '''if Requested=1 then begin
  sJOGLIFTBit:=1; JOGposition.StateOk:=10; exit;
end else
if Requested=0{and (JOGposition.TOM='2')and (sJOGLIFTBit=1){} then begin
  sJOGLIFTBit:=1; JOGposition.StateOk:=100; exit;
end else begin
  sJOGLIFTBit:=0; JOGposition.StateOk:=0; JOGposition.TOM:=0;
end;'''
WITH = 'with JOGposition do begin SelPosDir:=73; end;'


def source_for(body=BODY, module='uTranslate', uses='uPerf'):
    return f'''unit {module};
uses {uses};
{DECLARATIONS}
procedure ApplyJOG(Requested:Byte);
implementation
procedure ApplyJOG(Requested:Byte);
begin
  {body}
  {WITH}
end;
end.
'''


def convert(*, body=BODY, owner=OWNER, module='uTranslate', uses='uPerf', enabled=True):
    source = source_for(body, module, uses)
    path, owner_path = 'uTranslate.mpas', 'uPerf.mpas'
    project = StringProject([source,owner], [path,owner_path])
    return translate(source, path, target='STM32F767ZI', project_string_storage=project,
                     shuttle_fixed_sbits=enabled)


class ShuttleJogFlagTests(unittest.TestCase):
    def test_exact_stores_and_commented_predicates(self):
        code, result = convert()
        self.assertEqual(code.count('APCWriteRAMBit($2000F000, 32, 17, $1)'), 2)
        self.assertEqual(code.count('APCWriteRAMBit($2000F000, 32, 17, $0)'), 1)
        self.assertNotIn('APCReadRAMBit', code)
        self.assertTrue(result['requiresRAMBits'])
        self.assertFalse(result['requiresGPIO'])

    def test_rejects_live_read_bad_values_and_inside_with(self):
        for body in (BODY.replace("{and (JOGposition.TOM='2')and (sJOGLIFTBit=1){}", ' and (sJOGLIFTBit=1)'),
                     BODY.replace('sJOGLIFTBit:=0', 'sJOGLIFTBit:=1'), BODY.replace('StateOk:=100', 'StateOk:=10'),
                     'with JOGposition do begin '+BODY+' end;'):
            with self.subTest(body=body), self.assertRaisesRegex(CompatibilityError, 'MP022'):
                convert(body=body)

    def test_owner_layout_and_original_unit_required(self):
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(enabled=False)
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(module='uMainCycle')
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(owner=OWNER.replace('unit uPerf;', 'unit Other;'), uses='Other')
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(owner=OWNER.replace('MainStatus.17', 'MainStatus.18'))


if __name__ == '__main__':
    unittest.main()
