"""Trace value-only calls surrounding a local pointer WITH and compare inline copies."""
import json
from pathlib import Path
import re
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tmp/testdeps')]
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
from unicorn import arm_const as arm
import check_with_grouped_params as probe
from check_with_stable import digest
from compare_targets import machine
from compat.targets import get_target
import apc

WORK = ROOT/'build/with-stage-1020'
NAME = probe.NAME
KINDS = ('Byte','Byte','Word','Word','DWord','DWord')
FIELDS = ['Observed'+str(n) for n in range(6)]
PARAMS = ['Arg'+str(n) for n in range(6)]
BEFORE = ('First','Second','Lower','Upper','BeforeWide','AfterWide')
AFTER = ('Second','First','Upper','Lower','AfterWide','BeforeWide')


def reference():
    samples = []
    for _, low, high, first, second, before, after, _ in probe.ARGUMENTS:
        samples.extend([(first,second,low,high,before,after), (second,first,high,low,after,before)])
    return samples, probe.expected_values()+[value for sample in samples for value in sample]


def copies(names):
    return ''.join(f'  {field}:={name};\n' for field,name in zip(FIELDS,names,strict=True))


def source_bytes(called, size):
    def sample(names):
        text = '  Capture('+','.join(names)+');\n' if called else copies(names)
        for i, field in enumerate(FIELDS):
            text += f'  Results[Cursor+{i}]:={field};\n'
        return text+'  Cursor:=Cursor+6;\n'

    base = probe.source_bytes(probe.GROUPED).decode('ascii').replace('\r\n','\n')
    offset = len(probe.expected_values())
    text = base.replace(f'0..{offset}',f'0..{size}').replace(f'Results[{offset}]',f'Results[{size}]')
    declarations = '  Cursor:Word;\n'
    declarations += ''.join(f'  {k}:{v};\n' for k,v in zip(FIELDS,KINDS,strict=True))
    if called:
        declarations += 'procedure Capture(Arg0,Arg1:Byte;Arg2,Arg3:Word;Arg4,Arg5:DWord);\nbegin\n'
        declarations += copies(PARAMS)+'end;\n'
    text = text.replace('procedure StoreGrouped', declarations+'procedure StoreGrouped')
    text = text.replace('  Ptr:=@Item;', sample(BEFORE)+'  Ptr:=@Item;')
    text = text.replace('  Results[Offset+0]',sample(AFTER)+'  Results[Offset+0]')
    text = text.replace('  LabelRec.Head:=',f'  Cursor:={offset};\n  LabelRec.Head:=')
    return text.replace('\n','\r\n').encode('ascii')


def trace(out, target, owner, samples):
    symbols = (out/(NAME+'.symbols.txt')).read_text().splitlines()
    line, = [s for s in symbols if '_$$_CAPTURE$' in s]
    entry, _, symbol = line.split()
    entry = int(entry,16)
    asm = (out/(NAME+'.disasm.txt')).read_text()
    helper = asm.split('<'+symbol+'>:\n',1)[1].split('\n\n',1)[0]
    caller = asm.split('<'+owner['symbol']+'>:\n',1)[1].split('\n\n',1)[0]
    for op in ('strb','strh','str'):
        assert len(re.findall(r'\b'+op+r'(?:\.w)?\s',helper)) >= 2, helper
    sites = [int(x,16) for x in re.findall(r'(?m)^\s*(\w+):.*\bbl(?:\.w)?\s+\w+ <'+re.escape(symbol)+'>',caller)]
    assert len(sites)==2, caller
    condition = re.search(r'(?m)^\s*(\w+):.*\bcmp\s+\w+, #128\b',caller)
    assert sites[0] < int(condition[1],16) < sites[1]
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
    saved = [getattr(arm,'UC_ARM_REG_R'+str(i)) for i in range(4,12)]
    incoming = (arm.UC_ARM_REG_R0, arm.UC_ARM_REG_R1, arm.UC_ARM_REG_R2, arm.UC_ARM_REG_R3)
    calls, active, residues = [], [], set()

    def check(uc, pc, width, user):
        sp = uc.reg_read(arm.UC_ARM_REG_SP)
        state = (sp, *(uc.reg_read(r) for r in saved))
        if pc == entry:
            assert not active and len(calls)<len(samples)
            resume = uc.reg_read(arm.UC_ARM_REG_LR) & ~1
            assert resume == sites[len(calls)%2]+4
            active.append((resume,state))
            values = tuple(uc.reg_read(reg) for reg in incoming) + struct.unpack('<II',uc.mem_read(sp,8))
            assert values == samples[len(calls)], (len(calls),values)
            calls.append(values)
            residues.add(sp%8)
        else:
            assert active.pop() == (pc,state)
            if len(calls)==len(samples):
                uc.emu_stop()

    for address in (entry,sites[0]+4,sites[1]+4):
        cpu.hook_add(UC_HOOK_CODE, check, begin=address, end=address)
    cpu.emu_start(reset, 0, count=2000000)
    assert calls == samples and not active
    return dict(entry=hex(entry), symbol=symbol, callSites=list(map(hex,sites)), calls=len(calls),
                argumentChecks=6*len(calls), savedRegisterChecks=8*len(calls),
                stackRestores=len(calls), spMod8=sorted(residues))


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    samples, expected = reference()
    rows, sources = [], {}
    compiler = ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'
    files = [Path(__file__).resolve(), ROOT/'tests/check_with_grouped_params.py',
             ROOT/'tests/check_with_extra_local.py', ROOT/'tests/check_with_stable.py',
             ROOT/'tests/compare_targets.py', ROOT/'compat/sbit_calls.py', ROOT/'compat/with_scopes.py',
             ROOT/'compat/records.py', ROOT/'compat/ram_scopes.py', compiler]
    for case in ('called','inline'):
        folder = WORK/case
        folder.mkdir(parents=True,exist_ok=True)
        source = folder/(NAME+'.mpas')
        source.write_bytes(source_bytes(case=='called',len(expected)))
        sources[case] = source
        files.append(source)
    for name in ('STM32G030F6','STM32F103RB','STM32F401CC','STM32F767ZI','STM32H743VI'):
        target = get_target(name)
        for profile in ('debug','release'):
            cases = {}
            for case, source in sources.items():
                out = source.parent/name/profile
                info = apc.build(source, [], out, profile, target=name)
                manifest = json.loads((out/'build-result.json').read_bytes())
                assert manifest['sha256']==info['sha256']==digest(out/(NAME+'.bin'))
                assert manifest['compilerSha256']==digest(compiler)
                generated = (out/'generated'/(NAME+'.pas')).read_text()
                assert 'Ptr:=@Item;' in generated and 'with Ptr^ do begin' in generated
                assert generated.count('Capture(')==(3 if case=='called' else 0)
                owner = probe.observe(out,target,expected)
                cases[case] = dict(sha256=info['sha256'],flash=info['flashBytes'],staticRam=info['staticRamBytes'],
                                   rtlFingerprint=manifest['rtlFingerprint'],owner=owner)
                if case=='called':
                    cases[case]['helper'] = trace(out,target,owner,samples)
            assert cases['called']['rtlFingerprint']==cases['inline']['rtlFingerprint']
            rows.append(dict(target=name,profile=profile,cases=cases))
            print(name,profile,cases['called']['helper'],flush=True)
    report = dict(inputs={p.relative_to(ROOT).as_posix():digest(p) for p in files}, hardwareTested=False,
                  ownerArguments=probe.ARGUMENTS,helperArguments=samples,expected=expected,rows=rows)
    (WORK/'verified.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())


if __name__ == '__main__':
    main()
