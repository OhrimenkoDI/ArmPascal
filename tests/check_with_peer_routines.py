"""Trace independent procedures declared before and after the owner of WITH."""
import json
from pathlib import Path
import re
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tmp/testdeps')]
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
from unicorn import arm_const as arm
import check_with_grouped_params as owner
from check_with_stable import digest
from compare_targets import machine
from compat.targets import get_target
import apc

WORK = ROOT/'build/with-peer-routines'
NAME = owner.NAME
ORIGINAL = owner.expected_values()
PEER = """procedure SamplePeer(StorageAt,CodeA,CodeB:Word;Token:DWord);
var LeftMask,RightMask:Word;
    SavedToken:DWord;
begin
  LeftMask:=CodeA xor $55AA;
  RightMask:=CodeB xor $AA55;
  SavedToken:=Token xor $35A5A53C;
  Results[StorageAt]:=LeftMask;
  Results[StorageAt+1]:=RightMask;
  Results[StorageAt+2]:=SavedToken;
end;
"""


def peer_arguments():
    calls = []
    for _, low, high, _, _, before, after, _ in owner.ARGUMENTS:
        for a,b,w in ((low,high,before),(high,low,after)):
            calls.append((len(ORIGINAL)+len(calls)*3,a,b,w))
    return calls


def reference(calls):
    values = ORIGINAL.copy()
    for slot,a,b,w in calls:
        assert len(values) == slot
        values.extend((a ^ 0x55AA, b ^ 0xAA55, w ^ 0x35A5A53C))
    return values


def source_bytes(first, calls, size):
    # Reuse the unchanged neutral owner, its independent oracle and its
    # ARM argument checks. Only the two declaration blocks exchange places.
    text = owner.source_bytes(owner.GROUPED).decode('ascii').replace('\r\n','\n')
    start = text.index('procedure StoreGrouped')
    stop = text.index("begin\n  LabelRec.Head:='OK';",start)
    routine = text[start:stop]
    preamble = text[:start].replace(f'0..{len(ORIGINAL)}', f'0..{size}')
    declarations = PEER+routine if first else routine+PEER
    main = text[stop:].replace(f'Results[{len(ORIGINAL)}]', f'Results[{size}]')
    lines = []
    remaining = iter(calls)

    def invoke_peer():
        slot,a,b,w = next(remaining)
        return f'  SamplePeer({slot},{a},{b},\x24{w:08X});'

    for line in main.splitlines():
        if line.startswith('  StoreGrouped('):
            lines.extend((invoke_peer(),line,invoke_peer()))
        else:
            lines.append(line)
    assert next(remaining,None) is None
    return (preamble+declarations+'\n'.join(lines)+'\n').replace('\n','\r\n').encode('ascii')


def trace_order(out, target, owner_entry, wanted):
    # A second execution samples only routine entry points. The complete
    # execution (owner.observe) already checks the marker, RAM and alignment.
    config = machine(target)
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(config['cpuModel'])
    for base,size in config['regions']:
        cpu.mem_map(base,size)
    for base,size in config['ramRegions']:
        cpu.mem_write(base,b'\xa5'*size)
    image = (out/(NAME+'.bin')).read_bytes()
    cpu.mem_write(target.flash_base,image)
    initial_sp,reset = struct.unpack_from('<II',image)
    cpu.reg_write(arm.UC_ARM_REG_SP,initial_sp)
    cpu.reg_write(arm.UC_ARM_REG_XPSR,1 << 24)
    symbols = (out/(NAME+'.symbols.txt')).read_text().splitlines()
    line, = [s for s in symbols if '_$$_SAMPLEPEER$' in s]
    entry, _, symbol = line.split()
    entry = int(entry,16)
    asm = (out/(NAME+'.disasm.txt')).read_text()
    body = asm.split('<'+symbol+'>:\n',1)[1].split('\n\n',1)[0]
    xors = len(re.findall(r'\beors?\b',body))
    stores = len(re.findall(r'\bstr\b',body))
    assert xors >= 3 and stores >= 3, (xors,stores)
    calls, order, residues = [], [], set()

    def sample(uc, pc, width, user):
        if pc == owner_entry:
            order.append('owner')
            return
        order.append('peer')
        regs = (arm.UC_ARM_REG_R0, arm.UC_ARM_REG_R1, arm.UC_ARM_REG_R2, arm.UC_ARM_REG_R3)
        calls.append(tuple(uc.reg_read(reg) for reg in regs))
        residues.add(uc.reg_read(arm.UC_ARM_REG_SP) % 8)
        if len(calls) == len(wanted):
            uc.emu_stop()

    for address in (owner_entry, entry):
        cpu.hook_add(UC_HOOK_CODE, sample, begin=address, end=address)
    cpu.emu_start(reset,0,count=2000000)
    assert order == ['peer','owner','peer'] * len(owner.ARGUMENTS)
    for i,(actual,expected) in enumerate(zip(calls,wanted,strict=True)):
        assert actual == expected, (i,actual,expected)
    return dict(entry=hex(entry), symbol=symbol, calls=len(calls), argumentChecks=4*len(calls),
                spMod8=sorted(residues), xorInstructions=xors, wordStores=stores)


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    peer_calls = peer_arguments()
    expected = reference(peer_calls)
    files = [Path(__file__).resolve(), ROOT/'tests/check_with_grouped_params.py',
             ROOT/'tests/check_with_extra_local.py', ROOT/'tests/check_with_stable.py',
             ROOT/'tests/compare_targets.py', ROOT/'compat/with_scopes.py', ROOT/'compat/records.py',
             ROOT/'compat/ram_scopes.py', ROOT/'fpc-arm/source/compiler/ppcrossarm.exe']
    rows = []
    for case in ('peer-first','owner-first'):
        base = WORK/case
        base.mkdir(parents=True,exist_ok=True)
        source = base/(NAME+'.mpas')
        source.write_bytes(source_bytes(case=='peer-first',peer_calls,len(expected)))
        files.append(source)
        for name in ('STM32G030F6', 'STM32F103RB', 'STM32F401CC', 'STM32F767ZI', 'STM32H743VI'):
            target = get_target(name)
            for profile in ('debug', 'release'):
                out = base/name/profile
                info = apc.build(source, [], out, profile, target=name)
                assert digest(out/(NAME+'.bin')) == info['sha256']
                generated = (out/'generated'/(NAME+'.pas')).read_text()
                assert 'Ptr:=@Item;' in generated and 'with Ptr^ do begin' in generated
                direct = owner.observe(out,target,expected)
                peer = trace_order(out,target,int(direct['entry'],16),peer_calls)
                assert (int(peer['entry'],16)<int(direct['entry'],16)) == (case=='peer-first')
                rows.append(dict(case=case,target=name,profile=profile,sha256=info['sha256'],
                                 flash=info['flashBytes'],staticRam=info['staticRamBytes'],
                                 owner=direct,peer=peer))
                print(case,name,profile,direct['resultChecks'],direct['stackBytes'],flush=True)
    results = dict(inputs={p.relative_to(ROOT).as_posix():digest(p) for p in files},
                   hardwareTested=False, ownerArguments=owner.ARGUMENTS, peerArguments=peer_calls,
                   callSequence=['peer','owner','peer'], repetitions=len(owner.ARGUMENTS),
                   expected=expected, rows=rows)
    (WORK/'verified.json').write_bytes((json.dumps(results,indent=2)+'\n').encode())


if __name__ == '__main__':
    main()
