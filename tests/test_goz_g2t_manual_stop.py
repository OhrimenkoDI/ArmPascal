"""Check the exact GOZ-G2T manual-stop set and guarded clear beside two WITHs."""

from pathlib import Path
import re
import unittest

from compat import sbit_bindings
from compat.frontend import CompatibilityError, translate
from compat.goz_g2t_manual_stop import verified_manual_stop
from compat.string_project import StringProject


SOURCES = Path(__file__).resolve().parents[1] / 'legacy-snapshots/autonomy-20261206/GOZ-G2T'
TARGET = 'STM32F767ZI'
TRACK = ('with TrSt do begin Pt_x:=IntpXg+IntpsmX; Pt_y:=IntpYg+IntpsmX; '
         'Pt_CosFi:=IntpCosFi; Pt_SinFi:=IntpSinFi; end;')
OWNER = ('unit uPerf; var MainStatus:DWord; absolute 0x2000F000; '
         'msManEmerStop:sbit at MainStatus.0; implementation end.')
BODY = '''
if Command=1 then begin msManEmerStop:=1; exit; end;
if Command=2 then begin
  if msManEmerStop=1 then begin msManEmerStop:=0; end;
  exit;
end;
if Command=3 then begin {first} end else begin {second} end;
'''.format(first=TRACK, second=TRACK)
CONSUMER = '''unit uTranslate;
uses uPerf;
type TTrackState=record
  PrimCount:DWord;
  Pt_x,Pt_y,Pt_CosFi,Pt_SinFi: Real;
end;
var TrSt:TTrackState;
    IntpXg,IntpYg,IntpsmX,IntpCosFi,IntpSinFi:Real;
procedure Apply(Command:Byte);
implementation
procedure Apply(Command:Byte);
begin
  {body}
end;
end.
'''


def convert(body=BODY, owner=OWNER, consumer=CONSUMER, target=TARGET):
    source = consumer.format(body=body)
    project = StringProject([source, owner], ['uTranslate.mpas', 'uPerf.mpas'])
    return translate(source, 'uTranslate.mpas', target=target, project_string_storage=project)


class G2TManualStopTests(unittest.TestCase):
    @unittest.skipUnless((SOURCES/'uTranslate.mpas').is_file(), 'local GOZ-G2T snapshot missing')
    def test_exact_snapshot_static_shape(self):
        paths = [SOURCES/'uTranslate.mpas', SOURCES/'uPerf.mpas']
        originals = [path.read_bytes().decode('cp1251') for path in paths]
        project = StringProject(originals, paths)
        consumer, owner = project.modules
        shapes = sbit_bindings.named_with_scopes(consumer)
        self.assertEqual([(consumer.tokens[start].line, consumer.tokens[end].line) for start,end in shapes],
                         [(315,320), (692,697)])
        flags = re.search(r'^\s*MainStatus\s*:[^\r\n]+;', originals[1], re.M)[0]
        bit = re.search(r'^\s*msManEmerStop\s*:[^\r\n]+?;', originals[1], re.M)[0]
        declarations = StringProject([f'unit uPerf; var {flags} {bit} implementation end.'],
                                     ['uPerf.mpas']).modules[0]
        local = sbit_bindings.bind_local_sbits(declarations.tokens, declarations.path, TARGET, project)
        self.assertEqual(owner.name, declarations.name)
        self.assertEqual(verified_manual_stop(consumer, local, {'msmanemerstop': declarations}, shapes),
                         {'msmanemerstop'})

    def test_lowering_preserves_the_original_bit_accesses(self):
        code, result = convert()
        for name in ('APCWriteRAMBit($2000F000, 32, 0, $1)', 'APCReadRAMBit($2000F000, 32, 0)',
                     'APCWriteRAMBit($2000F000, 32, 0, $0)'):
            self.assertIn(name, code)
        self.assertTrue(result['requiresRAMBits'])
        self.assertEqual(code.casefold().count('with trst do'), 2)

    def test_rejects_changed_owner_storage_and_bit(self):
        for owner in (OWNER.replace('MainStatus.0', 'MainStatus.1'),
                      OWNER.replace('0x2000F000','0x2000F004'),
                      OWNER.replace('MainStatus:DWord','MainStatus:Word')):
            with self.subTest(owner=owner), self.assertRaisesRegex(CompatibilityError, 'MP022'):
                convert(owner=owner)

    def test_rejects_other_names_and_unmeasured_control_flow(self):
        for body in (BODY.replace('Pt_y:=IntpYg+IntpsmX','Pt_y:=IntpsmX'),
                     BODY.replace('msManEmerStop=1','msManEmerStop=0'),
                     BODY.replace('msManEmerStop:=1; exit','msManEmerStop:=0; exit'),
                     BODY.replace('Pt_CosFi:=IntpCosFi','msManEmerStop:=1'),
                     BODY.replace(f'if Command=3 then begin {TRACK} end else begin {TRACK} end;', TRACK),
                     BODY.replace(f'if Command=3 then begin {TRACK} end else begin {TRACK} end;', TRACK*3)):
            with self.subTest(body=body), self.assertRaisesRegex(CompatibilityError, 'MP022'):
                convert(body=body)
        with self.assertRaisesRegex(CompatibilityError, 'MP022'):
            convert(consumer=CONSUMER.replace('unit uTranslate;', 'unit NotTranslate;'))

    def test_does_not_approve_another_fixed_ram_bit(self):
        owner = OWNER.replace('implementation', 'OtherBit:sbit at MainStatus.1; implementation')
        with self.assertRaisesRegex(CompatibilityError, 'MP022.*ordinary F767 RAM'):
            convert(body=BODY + '\nOtherBit:=0;', owner=owner)


if __name__ == '__main__':
    unittest.main()
