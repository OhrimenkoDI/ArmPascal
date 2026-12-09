"""Compare isolated F767 PowerGraph byte packets and timer values."""
import argparse
import json
from pathlib import Path
import re
import struct
import zlib

import apc
import compare_targets as native
from compat.corpus import sha, verify_snapshot
from run_dma_config import write
from run_f767_goz_uart import EXIT, build_machine, read_symbols
from run_f767_shuttle_pwm import TARGET
from run_goz_shuttle_dtcm_profile import write_fixture
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC


WORK = apc.ROOT / 'build/f767-legacy-powergraph'
SNAPSHOTS = apc.ROOT / 'legacy-snapshots/autonomy-20261206'
MODES = ('GOZ-Shuttle', 'GOZ-G2T', 'Aero15t')
NAME = 'LegacyPowerGraphProbe'
MASKS = (0, 1, 0x80000000, 0x80000001, 0x55555555, 0xAAAAAAAA, 0xF2345678, 0xFFFFFFFF)
NUMBERS = (0, 1, -1, 255, 256, -256, 32767, -32768) + tuple(1234*i-18000 for i in range(24))
CAPACITY = 76
SENTINEL = b'\xA5'


def clean(source):
    return '\n'.join(line.partition('//')[0].strip() for line in source.splitlines() if line.partition('//')[0].strip())


def bodies(project):
    path = SNAPSHOTS / project / 'Libs/uPowerGraphUDP.mpas'
    source = path.read_text(encoding='cp1251').split('implementation',1)[1]
    declarations, routines = source.split('procedure PGSendDATA;', 1)
    send, tail = routines.split('\nend;',1)
    reset = tail.split('procedure PGResetDATA;',1)[1].split('\nend;',1)[0]
    # The fixture runs the original send and reset procedure bodies.
    return tuple(map(clean,(declarations, 'procedure PGSendDATA;'+send+'\nend;',
                            'procedure PGResetDATA;'+reset+'\nend;')))


def fixture(project):
    declarations, send, reset = bodies(project)
    crc_source = (SNAPSHOTS/project/'Libs/uCRC32.mpas').read_text(encoding='cp1251')
    table = re.search(r'(?is)\btable:\s*array\[0\.\.255\]\s+of\s+DWord\s*=\s*\(.*?\);',crc_source)[0]
    source = WORK / 'fixtures' / project / f'{NAME}.mpas'
    source.parent.mkdir(parents=True, exist_ok=True)
    write_fixture(source, f'''program {NAME};
const
{table}
{declarations}
   vPowerGraph_MAK: array[0..5] of Byte;
   vPowerGraph_IP: array[0..3] of Byte;
   CaptureData: array[0..75] of Byte;
   CaptureSize, CaptureFirstPort, CaptureSecondPort: Word;
   CaptureAddress: DWord;
procedure SendUDPData(var REMMAC: array[0..5] of Byte; var REMIP: array[0..3] of Byte;
                      FirstPort,SecondPort: Word; Address: ^Byte; Count: Word);
begin
  CaptureSize := Count;
  CaptureFirstPort := FirstPort;
  CaptureSecondPort := SecondPort;
  CaptureAddress := DWord(Address);
  memcpy(@CaptureData,Address,Count);
end;
{reset}
{send}
begin
  PGSendDATA;
  while true do;
end.
''')
    return source


def symbols_for_native(project, *, reuse):
    native.WORK = WORK / 'references' / project
    source = fixture(project)
    if reuse:
        out = native.WORK / TARGET.name / 'mikroPascal'
    else:
        compiler = native.prepare_native(TARGET)
        out, _ = native.build_native(compiler, TARGET, source, [],libraries=['__Lib_String.emcl'])
    listing = out / f'{NAME}.lst'
    binary = out / f'{NAME}.bin'
    sections = {name.casefold():int(address,16) for address, _, name in
                re.findall(r'^(0x[\dA-Fa-f]+)\s+\[(\d+)\]\s+(\S+)',listing.read_text(encoding='cp1251'),re.M)}
    return binary, {key: sections[f'_{key}'] for key in ('pgsenddata','pgbuf','pwdata',
                    'capturedata','capturesize','capturefirstport','capturesecondport','captureaddress')}


def source_packet(mask):
    packet = b'ADCO' + struct.pack('<I',mask)
    packet += b''.join(struct.pack('<h',n) for bit,n in enumerate(NUMBERS) if mask & (1<<bit))
    return packet + struct.pack('<I',zlib.crc32(packet))


def inspect(binary, sections):
    image = binary.read_bytes()
    reports = {}
    for mask in MASKS:
        cpu = build_machine(image)
        base = sections['pgbuf']
        data = sections['pwdata']
        cpu.mem_write(base,SENTINEL*CAPACITY)
        def invoke(name):
            cpu.reg_write(UC_ARM_REG_LR, EXIT|1)
            cpu.emu_start(sections[name]|1,EXIT,count=30000)
            assert cpu.reg_read(UC_ARM_REG_PC)==EXIT

        if 'powergraphinit' in sections:
            invoke('powergraphinit')
            assert bytes(cpu.mem_read(data,8))==b'ADCO'+bytes(4)
            invoke('powergraphudpcycle')
            assert int.from_bytes(cpu.mem_read(sections['timerudppg'],4),'little')==1111
        cpu.mem_write(data,b'ADCO'+struct.pack('<I',mask)+struct.pack('<32h',*NUMBERS))
        cpu.mem_write(sections['capturedata'], SENTINEL*CAPACITY)
        invoke('pgsenddata')
        def load(name,width):
            return int.from_bytes(cpu.mem_read(sections[name],width),'little')
        size = load('capturesize',2)
        packet = bytes(cpu.mem_read(sections['capturedata'],size))
        wanted = source_packet(mask)
        assert size == len(wanted), (mask,size,wanted.hex())
        assert load('capturefirstport',2)==31078 and load('capturesecondport',2)==31079
        assert load('captureaddress',4)==base
        assert load('pwdata',4)==int.from_bytes(b'ADCO','little')
        assert bytes(cpu.mem_read(data+4,68))==bytes(4)+struct.pack('<32h',*NUMBERS)
        assert packet==wanted, (f'{mask:08x}',packet.hex(),wanted.hex(),bytes(cpu.mem_read(base,CAPACITY)).hex())
        assert bytes(cpu.mem_read(base,CAPACITY)) == packet+SENTINEL*(CAPACITY-size)
        reports[f'{mask:08x}']={'packet':packet.hex(),'size':size,'sourceAddress':base}
    return reports


def aero15t_arm():
    directory = WORK/'fixtures/Aero15t-arm'
    directory.mkdir(parents=True,exist_ok=True)
    source = directory/(NAME+'.mpas')
    write(source, f'''program {NAME};
uses uPowerGraphUDP, Drv_Ethernet;
begin
  PowerGraphInit;
  PowerGraphUDPCycle;
  PGSendDATA;
  while true do;
end.
''')
    fixtures = {
        'uPerf': 'unit uPerf; var Flags:DWord; PGMAKisOk:sbit at Flags.1; implementation end.',
        'uMainConst': 'unit uMainConst; const cSyperCycle=18; implementation end.',
        'uMainVar': 'unit uMainVar; implementation end.',
        'Drv_Ethernet': '''unit Drv_Ethernet;
type TMAC_Addr = array[0..5] of Byte;
     TIP_Addr = array[0..3] of Byte;
const cEth_Mac_Zero:TMAC_Addr = (0,0,0,0,0,0);
var vPowerGraph_MAK:TMAC_Addr;
    vPowerGraph_IP:TIP_Addr;
    CaptureData:array[0..75] of Byte;
    CaptureSize,CaptureFirstPort,CaptureSecondPort:Word;
    CaptureAddress:DWord;
procedure SendUDPData(var REMMAC:TMAC_Addr; var REMIP:TIP_Addr;
                      FirstPort,SecondPort:Word; Address:^Byte; Count:Word);
function IsSame_MAC(constref First,Second:TMAC_Addr):Boolean;
procedure Send_ARP_FOR(var IpAddress:TIP_Addr);
implementation
procedure SendUDPData(var REMMAC:TMAC_Addr; var REMIP:TIP_Addr;
                      FirstPort,SecondPort:Word; Address:^Byte; Count:Word);
begin
  CaptureSize:=Count;
  CaptureFirstPort:=FirstPort;
  CaptureSecondPort:=SecondPort;
  CaptureAddress:=DWord(Address);
  memcpy(@CaptureData,Address,Count);
end;
function IsSame_MAC(constref First,Second:TMAC_Addr):Boolean;
var I:Byte;
begin
  Result:=True;
  for I:=0 to 5 do Result:=Result and (First[I]=Second[I]);
end;
procedure Send_ARP_FOR(var IpAddress:TIP_Addr);
begin end;
end.
''',
    }
    units = []
    for name,text in fixtures.items():
        path = directory/(name+'.mpas')
        write(path,text)
        units.append(path)
    units.extend(SNAPSHOTS/'Aero15t'/'Libs'/name for name in ('uCRC32.mpas','uPowerGraphUDP.mpas'))
    results = {}
    for profile in ('debug','release'):
        out = WORK/'Aero15t-arm'/profile
        built = apc.build(source,units,out,profile,target=TARGET.name,
                          libraries=('bit-ops-f767',),fixes=('legacy-f767-powergraph',))
        symbols = read_symbols(out/(NAME+'.symbols.txt'))
        names = ('pgsenddata','pgbuf','pwdata','capturedata','capturesize',
                 'capturefirstport','capturesecondport','captureaddress',
                 'powergraphinit','powergraphudpcycle','timerudppg')
        sections = {}
        for name in names:
            address, = (value for symbol,value in symbols.items() if symbol.endswith('_$$_'+name.upper()))
            sections[name] = address
        packets = inspect(out/(NAME+'.bin'),sections)
        results[profile] = {'flashBytes':built['flashBytes'], 'sha256':built['sha256'], 'cases':packets}
        print('Aero15t',profile,len(packets),'ARM payloads and 1111-tick timer',flush=True)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reuse-native',action='store_true')
    options = parser.parse_args()
    snapshots = {project: verify_snapshot(SNAPSHOTS/project) for project in MODES}
    assert all(bodies(MODES[0])==bodies(project) for project in MODES[1:])
    results = {'native':{}}
    for project in MODES:
        binary, symbols = symbols_for_native(project,reuse=options.reuse_native)
        result = inspect(binary,symbols)
        results['native'][project]={'sha256':sha(binary),'cases':result}
        print(project,len(result),'native payloads',flush=True)
    results['aero15tArm'] = aero15t_arm()
    native_packets = results['native']['Aero15t']['cases']
    for profile in results['aero15tArm'].values():
        assert all(case['packet']==native_packets[mask]['packet'] for mask,case in profile['cases'].items())
    assert snapshots=={project: verify_snapshot(SNAPSHOTS/project) for project in MODES}
    WORK.mkdir(parents=True,exist_ok=True)
    (WORK/'results.json').write_text(json.dumps(results,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
