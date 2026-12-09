"""Compare FPC Ethernet register access forms before choosing a legacy lowering."""
import argparse
from collections import defaultdict, deque
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
from unittest.mock import patch

from unicorn import (Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE,
                     UC_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB)
from unicorn.arm_const import (UC_CPU_ARM_CORTEX_M7, UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1,
                               UC_ARM_REG_SP, UC_ARM_REG_XPSR)

import apc
import compare_targets as legacy
from compat.frontend import translate
from compat.project import read_source
from compat.targets import TARGETS
from emulator_version import engine_info
from run_goz_window_move_audit import IMAGE_SHA256


ROOT = Path(__file__).resolve().parents[1]
HAL = ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Window/Ethernet/HAL_Ethernet.mpas'
HAL_SHA = 'fc1a98ded40db18096742ededd1b5c40ccb285c610e89b577ec0740edbd04319'
WORK = ROOT/'build/f767-eth-mmio-strategy'
TARGET = TARGETS['STM32F767ZI']
BASE = 0x40028000
RETURN = TARGET.flash_base+0xfff0
VARIANTS = {
    'Pointer':'Dev^.Instance^.', 'Record':'FixedEth.', 'Word':'Direct',
    'PointerNoCSE':'Dev^.Instance^.', 'RecordNoCSE':'FixedEth.', 'Accessor':None,
}
ACCESS_FIELDS = ('DMABMR', 'MACMIIAR', 'DMASR', 'DMAIER')
BUSES = {
    'DMABMR': [0x100, 0x101, 0x101, 0x100],
    'MACMIIAR': [0x105, 0x106, 0x135, 0x150],
    'DMAIER': [0x2000],
}
BODY = """  REG_DMABMR := REG_DMABMR or 1;
  Spins := 0;
  while (REG_DMABMR and 1) <> 0 do begin
    Inc(Spins);
    if Spins=16 then Break;
  end;
  First := REG_MACMIIAR;
  Second := REG_MACMIIAR;
  Results[0] := Spins; Results[1] := First; Results[2] := Second;
  Results[3] := REG_MACMIIAR xor REG_MACMIIAR;
  REG_DMASR := $84;
  REG_DMASR := $84;
  REG_DMAIER := REG_DMAIER or $40;"""


def register_block():
    assert hashlib.sha256(HAL.read_bytes()).hexdigest() == HAL_SHA
    source = read_source(HAL)[0]
    block, = re.findall(r'(?ims)^\s*(TETH_TypeDef\s*=\s*Record\b.*?^\s*End;)', source)
    offsets = {}
    offset = 0
    for line in block.splitlines()[1:-1]:
        kind = re.fullmatch(r'\s*(\w+)\s*:\s*(?:Array\[0\.\.(\d+)(-1)?\] of )?DWord;.*',
                            line, re.I)
        assert kind, line
        name, bound, size_not_bound = kind.groups()
        offsets[name] = offset
        offset += 4*(1 if bound is None else int(bound)+(not size_not_bound))
    assert (len(offsets),offset) == (67,0x1058)
    assert {name:offsets[name] for name in ACCESS_FIELDS} == {
        'DMABMR':0x1000,'MACMIIAR':0x10,'DMASR':0x1014,'DMAIER':0x101c}
    return block, offsets, offset


def probe(block, offsets):
    declarations = ['FixedEth:TETH_TypeDef;', *(f'Direct{name}:DWord;' for name in ACCESS_FIELDS)]
    routines = []
    for variant, prefix in VARIANTS.items():
        has_handle = variant.startswith('Pointer') or variant == 'Accessor'
        parameter = '(Dev:PEthHandle)' if has_handle else ''
        if variant == 'Accessor':
            body = re.sub(r'REG_([A-Z]+) := ([^;]+);', r'WritePort(@Dev^.Instance^.\1, \2);', BODY)
            body = re.sub(r'REG_([A-Z]+)', r'ReadPort(@Dev^.Instance^.\1)', body)
        else:
            body = BODY.replace('REG_',prefix)
        routines.append(f'procedure Test{variant}{parameter};\nvar First,Second,Spins:DWord;\nbegin\n'
                        +body+'\nend;')
    sizes = [f'  Results[{i}]:=DWord(@FixedEth.{name})-DWord(@FixedEth);'
             for i,name in enumerate(offsets)]
    return '\n'.join(['program EthMMIOProbe;', 'type', block,
                      '  PEthRegs=^TETH_TypeDef; TEthHandle=record Instance:PEthRegs; end;',
                      '  PEthHandle=^TEthHandle;',
                      'var Results:array[0..68] of DWord; Handle:TEthHandle;',
                      *declarations,
                      'function ReadPort(Port:^DWord):DWord; begin Result:=Port^; end;',
                      'procedure WritePort(Port:^DWord; Value:DWord); begin Port^:=Value; end;',
                      *routines, 'procedure TestLayout;', 'begin', *sizes,
                      '  Results[67]:=SizeOf(TETH_TypeDef); Results[68]:=DWord(@FixedEth);',
                      'end;', 'begin',
                      '  Handle.Instance:=@FixedEth;',
                      '  TestPointer(@Handle); TestRecord; TestWord;',
                      '  TestPointerNoCSE(@Handle); TestRecordNoCSE; TestAccessor(@Handle); TestLayout;',
                      '  while true do;', 'end.', '']).replace('\r\n','\n')


def compiler_input(*args, offsets, **kwargs):
    """Inject ordinary FPC absolutes only in the probe, after legacy translation."""
    source, mapping = translate(*args, **kwargs)
    position = 'FixedEth:TETH_TypeDef;'
    assert source.count(position) == 1
    source = source.replace(position, f'FixedEth:TETH_TypeDef absolute ${BASE:08X};')
    for name in ACCESS_FIELDS:
        position = f'Direct{name}:DWord;'
        assert source.count(position) == 1
        source = source.replace(position, f'Direct{name}:DWord absolute ${BASE+offsets[name]:08X};')
    pattern = r'(?ims)^(procedure Test(?:Pointer|Record)NoCSE\b.*?^end;)'
    source, changes = re.subn(pattern, r'{$PUSH}{$OPTIMIZATION NOCSE} \1 {$POP}', source)
    assert changes == 2
    return source, mapping


def observe(image, entry, result, offsets, count, mask=0, instance=BASE):
    cpu = Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    cpu.mem_map(TARGET.flash_base,0x10000)
    cpu.mem_write(TARGET.flash_base,image)
    cpu.mem_map(TARGET.ram_base,TARGET.ram_bytes)
    if count and result < TARGET.ram_base:
        cpu.mem_map(0x20000000,0x20000)
    cpu.mem_map(BASE,0x2000)
    handle = TARGET.ram_base+0x1000
    stack = TARGET.ram_base+TARGET.ram_bytes-16
    cpu.mem_write(handle,struct.pack('<I',instance))
    cpu.mem_write(stack,struct.pack('<I',handle))
    for reg,value in ((UC_ARM_REG_R0,handle), (UC_ARM_REG_R1,mask), (UC_ARM_REG_LR,RETURN|1), (UC_ARM_REG_XPSR,1<<24),
                      (UC_ARM_REG_SP,stack)):
        cpu.reg_write(reg,value)
    supply = defaultdict(deque,{BASE+offsets[name]:deque(values) for name,values in BUSES.items()})
    trace = []
    returned = []

    def code(current,address,_width,_user):
        if address == RETURN:
            returned.append(True)
            current.emu_stop()

    def memory(current,access,address,width,value,_user):
        if not BASE <= address < BASE+0x2000:
            return
        if access == UC_MEM_WRITE:
            trace.append(['write',address-BASE,width,value])
        else:
            available = supply[address]
            value = available.popleft() if available else 0
            current.mem_write(address,value.to_bytes(width,'little'))
            trace.append(['read',address-BASE,width,value])

    cpu.hook_add(UC_HOOK_CODE,code)
    cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory)
    cpu.emu_start(entry|1,0,count=5000)
    return {'returned':bool(returned),'trace':trace,
            'values':list(struct.unpack(f'<{count}I',cpu.mem_read(result,count*4))) if count else []}


def expected(offsets):
    events = [('read','DMABMR',0x100), ('write','DMABMR',0x101),
              *(('read','DMABMR',value) for value in (0x101,0x101,0x100)),
              *(('read','MACMIIAR',value) for value in BUSES['MACMIIAR']),
              ('write','DMASR',0x84),('write','DMASR',0x84),
              ('read','DMAIER',0x2000),('write','DMAIER',0x2040)]
    return {'returned':True, 'trace':[[op,offsets[name],4,value] for op,name,value in events],
            'values':[2,0x105,0x106,0x135^0x150]}


def native_reference(path, offsets):
    image = path.read_bytes()
    assert hashlib.sha256(image).hexdigest() == IMAGE_SHA256
    clear = 0x08005f8c
    enable = 0x080018b4
    mask = 0x84
    expected_clear = [['write',offsets['DMASR'],4,mask]]
    expected_enable = [['read',offsets['DMAIER'],4,0x2000], ['write',offsets['DMAIER'],4,0x2000|mask]]
    rows = {}
    for name, entry, end, expected_events in (('clear',clear,clear+12,expected_clear),
                                              ('enable',enable,enable+16,expected_enable)):
        row = observe(image, entry, 0, offsets, 0, mask=mask)
        assert row['returned'] and row['trace'] == expected_events, row
        bin_dir = apc.backend().tools({'root':ROOT})['armGnuBin']
        tool = Path(bin_dir)/'arm-none-eabi-objdump.exe'
        info = subprocess.check_output([tool,'--version']).decode('ascii').splitlines()[0]
        command = ['-b','binary','-m','arm','-M','force-thumb','--adjust-vma=0x08000000','-D',
                   f'--start-address={entry:#x}',f'--stop-address={end:#x}']
        disassembly = subprocess.check_output([tool,*command,path]).decode('ascii').replace('\r\n','\n')
        output = WORK/f'native-{name}.txt'
        output.write_text(disassembly,encoding='ascii',newline='\n')
        rows[name] = {'entry':f'0x{entry:08X}','trace':row['trace'],'disassembler':info,'options':command,
                      'disassemblySha256':hashlib.sha256(output.read_bytes()).hexdigest()}
    return {'imageSha256':IMAGE_SHA256, 'operations':rows}


def native_volatile_reads(offsets):
    source = WORK/'inputs/EthVolatileNative.mpas'
    source.write_bytes("""program EthVolatileNative;
type TRegisters=record Control:DWord; end;
     PRegisters=^TRegisters;
     THandle=record Instance:PRegisters; end;
     PHandle=^THandle;
var
  RegBlock:TRegisters; absolute 0x40028010; volatile; sfr; far;
  RegWord:DWord; absolute 0x40028010; volatile; sfr;
  Handle:THandle; Results:array[0..1] of DWord;
procedure TestIndirect(Dev:PHandle);
begin
  Results[0]:=Dev^.Instance^.Control xor Dev^.Instance^.Control;
end;
procedure TestAbsolute;
begin
  Results[0]:=RegWord xor RegWord;
end;
procedure TestRecordAbsolute;
begin
  Results[0]:=RegBlock.Control xor RegBlock.Control;
end;
begin
  Handle.Instance:=@RegBlock;
  TestIndirect(@Handle); TestAbsolute; TestRecordAbsolute;
  while true do;
end.
""".replace('\n','\r\n').encode('ascii'))
    legacy.WORK = WORK/'native'
    compiler = legacy.prepare_native(TARGET)
    out, built = legacy.build_native(compiler, TARGET, source, [])
    image = (out/(source.stem+'.bin')).read_bytes()
    listing_file = out/(source.stem+'.lst')
    listing = listing_file.read_text(encoding='cp1251')
    result, = (row['address'] for row in built['symbols'] if row['name'] == '_Results')
    rows = {}
    for routine in ('Indirect','Absolute','RecordAbsolute'):
        start = listing.index(f'_Test{routine}:')
        entry = int(re.search(r'^0x([\dA-Fa-f]+)\s',listing[start:],re.M)[1],16)
        row = observe(image,entry,result,offsets,1,instance=BASE+offsets['MACMIIAR'])
        read_values = BUSES['MACMIIAR'][:1 if routine == 'Indirect' else 2]
        assert row == {'returned':True,'trace':[['read',offsets['MACMIIAR'],4,v] for v in read_values],
                       'values':[0 if routine == 'Indirect' else 3]}, (routine,row)
        rows[routine] = {'entry':f'0x{entry:08X}',**row}
    return {'nativeImageSha256':built['sha256'],'compilerSha256':built['inputHashes']['mPARM.exe'],
            'listingSha256':hashlib.sha256(listing_file.read_bytes()).hexdigest(),'observed':rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('native_bin', type=Path)
    options = parser.parse_args()
    block, offsets, size = register_block()
    source = WORK/'inputs/EthMMIOProbe.mpas'
    source.parent.mkdir(parents=True,exist_ok=True)
    source.write_bytes(probe(block, offsets).replace('\n','\r\n').encode('ascii'))
    report = {'target':TARGET.name,'sourceSha256':HAL_SHA,'hardwareTested':False,
              'emulator':engine_info(),'recordBytes':size,'recordOffsets':offsets,
              'expected':expected(offsets),'native':native_reference(options.native_bin, offsets),
              'nativeVolatileReads':native_volatile_reads(offsets),'profiles':{}}
    for profile in ('debug','release'):
        out = WORK/profile
        with patch('apc.translate',side_effect=lambda *a,**k:compiler_input(*a,offsets=offsets,**k)):
            built = apc.build(source, [], out, profile, target=TARGET.name)
        image = (out/(source.stem+'.bin')).read_bytes()
        fields = [line.split() for line in (out/(source.stem+'.symbols.txt')).read_text().splitlines()]
        symbols = {parts[2]:int(parts[0],16) for parts in fields if len(parts) == 3}
        result, = (value for name,value in symbols.items() if name.endswith('_$$_RESULTS'))
        observed = {}
        for variant in ('Layout',*VARIANTS):
            entry, = (v for k,v in symbols.items() if re.search(r'_\$\$_TEST'+variant.upper()+r'(\$|$)',k))
            row = observe(image,entry,result,offsets,69 if variant == 'Layout' else 4)
            assert row['returned'], (profile,variant,row)
            if variant == 'Layout':
                assert row == {'returned':True,'trace':[],'values':[*offsets.values(),size,BASE]}, row
            else:
                row['matchesExpected'] = row == report['expected']
                exact = profile == 'debug' or variant.endswith('NoCSE') or variant == 'Accessor'
                assert row['matchesExpected'] == exact, (variant,row)
                if not row['matchesExpected']:
                    reference = report['expected']
                    assert row['trace'] == reference['trace'][:8]+reference['trace'][9:], (variant,row)
                    assert row['values'] == [*reference['values'][:3],0], (variant,row)
            observed[variant] = row
        asm = out/(source.stem+'.disasm.txt')
        report['profiles'][profile] = {'binSha256':built['sha256'],
                                       'disassemblySha256':hashlib.sha256(asm.read_bytes()).hexdigest(),
                                       'observed':observed}
        print(profile, {key:observed[key]['matchesExpected'] for key in VARIANTS})
    (ROOT/'reports/f767-eth-mmio-strategy-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
