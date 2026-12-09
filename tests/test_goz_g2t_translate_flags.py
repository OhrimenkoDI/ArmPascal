"""Check GOZ-G2T fixed bit groups and the independent unreachable LoadPG path."""

import unittest

from compat.frontend import CompatibilityError, translate
from compat.goz_g2t_translate_flags import FORCE_FLAGS, RESET_OUTPUTS, SHUTDOWN_OUTPUTS
from compat.string_project import StringProject
from test_goz_g2t_manual_stop import TRACK


TARGET = 'STM32F767ZI'
SLOTS = ('MainStatus', 'InpPhys', 'InpProg', 'InpMask', 'InpUser', 'OutPhys', 'OutProg', 'OutMask', 'OutUser')
ADDRESS = {name: 0x2000F000 + 4*i for i,name in enumerate(SLOTS)}


def owner_source():
    variables = [f'{name}:DWord; absolute ${address:X};' for name,address in ADDRESS.items()]
    bits = ['msManEmerStop:sbit at MainStatus.0;', 'sTrackGoOn:sbit at MainStatus.1;']
    bits += [f'{name}:sbit at MainStatus.{bit};' for name,bit,_ in FORCE_FLAGS]
    for name,direct,bit,_ in RESET_OUTPUTS+SHUTDOWN_OUTPUTS:
        bits.extend((f'{direct}:sbit at OutProg.{bit};', f'{name}:sbit at {direct};'))
    return 'unit uPerf;\nvar\n' + '\n'.join(variables+bits) + '\nimplementation end.\n'


def source_groups():
    reset = ' '.join(f'{name}:={value};' for name,_,_,value in RESET_OUTPUTS)
    shutdown = ' '.join(f'{name}:={value};' for name,_,_,value in SHUTDOWN_OUTPUTS)
    force_names = ('ProbeMove', 'ProbeOutput', 'ProbeInput')
    force_headers = [f'procedure {routine}(bval:Byte);' for routine in force_names]
    forces = [f'{header} begin if bval=1 then begin {flag}:=1; {setup} '
              f'end else begin {flag}:=0; end; exit; end;'
              for header,(flag,_,setup) in zip(force_headers, FORCE_FLAGS, strict=True)]
    return f'''unit uTranslate;
uses uPerf;
type TTrackState=record PrimCount:DWord; Pt_x,Pt_y,Pt_CosFi,Pt_SinFi:Real; end;
var TrSt:TTrackState;
    IntpXg,IntpYg,IntpsmX,IntpCosFi,IntpSinFi:Real;
    TrackSolve50:Word;
procedure ScopeProbe(Command:Byte);
procedure ProbeReset;
procedure ProbeShutdown(Command:Boolean);
{' '.join(force_headers)}
function ProbeGuard:DWord;
procedure LoadPG(dval:Word);
implementation
procedure ScopeProbe(Command:Byte);
begin
  if Command=1 then begin msManEmerStop:=1; exit; end;
  if Command=2 then begin {TRACK} end else begin {TRACK} end;
end;
procedure ProbeReset;
begin
  if true then begin
    if msManEmerStop=1 then begin msManEmerStop:=0; {reset} end;
  end;
end;
procedure ProbeShutdown(Command:Boolean);
begin
  if Command then begin {shutdown} end;
end;
function ProbeGuard:DWord;
begin
  Result:=0;
  if sForceMoveBit=0 then exit;
  Result:=1;
end;
{' '.join(forces)}
procedure LoadPG(dval:Word);
var i:Integer;
begin
  exit;
  case dval of
    {' '.join(f'{i}:begin TrSt.PrimCount:=0; sTrackGoOn:=0; TrackSolve50:=0; end;' for i in (0,1,2,3,10,11))}
  end;
end;
end.
'''


def convert(source=None, owner=None, target=TARGET):
    source = source_groups() if source is None else source
    owner = owner_source() if owner is None else owner
    project = StringProject([source,owner], ['uTranslate.mpas','uPerf.mpas'])
    return translate(source, 'uTranslate.mpas', target=target, project_string_storage=project)


class G2TTranslateFlagTests(unittest.TestCase):
    def test_all_live_groups_lower_at_exact_addresses(self):
        code, result = convert()
        for _, _, bit, _ in RESET_OUTPUTS+SHUTDOWN_OUTPUTS:
            self.assertIn(f'APCWriteRAMBit($2000F018, 32, {bit}, $0)', code)
        for _, bit, _ in FORCE_FLAGS:
            for value in (0,1):
                self.assertIn(f'APCWriteRAMBit($2000F000, 32, {bit}, ${value})', code)
        self.assertIn('APCReadRAMBit($2000F000, 32, 22)', code)
        self.assertTrue(result['requiresRAMBits'])

    def test_rejects_high_bits_alias_change_or_unexpected_form(self):
        variants = [
            (None, owner_source().replace('uz1_o3:sbit at OutProg.6;', 'uz1_o3:sbit at OutProg.7;')),
            (None, owner_source().replace('uz1_o3:sbit at OutProg.6;', 'uz1_o3:sbit at InpProg.6;')),
            (source_groups().replace('oxuz1_parset:=0;', 'oxuz1_parset:=1;'), None),
            (source_groups().replace('boolean ( 0 )', 'boolean ( 1 )'), None),
            (source_groups().replace('if sForceMoveBit=0 then exit;', 'if sForceMoveBit=1 then exit;'), None),
            (source_groups().replace('outuser := outprog ;', 'outuser := outphys ;'), None),
            (source_groups().replace('Pt_CosFi:=IntpCosFi', 'oxuz1_parset:=0'), None),
        ]
        for source,owner in variants:
            with self.subTest(source=source,owner=owner), self.assertRaisesRegex(CompatibilityError,'MP022'):
                convert(source,owner)

    def test_track_clear_requires_first_unconditional_exit(self):
        source = source_groups()
        self.assertEqual(convert()[0].count('APCWriteRAMBit($2000F000, 32, 1, $0)'),6)
        for modified in (source.replace('  exit;\n  case dval of','  if dval=0 then exit;\n  case dval of'),
                         source.replace('  exit;\n  case dval of','  case dval of'),
                         source.replace('  if Command then begin', '  sTrackGoOn:=0; if Command then begin')):
            with self.subTest(modified=modified), self.assertRaisesRegex(CompatibilityError,'MP022'):
                convert(modified)


if __name__ == '__main__':
    unittest.main()
