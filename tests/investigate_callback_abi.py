"""Research only: native callbacks vs an explicit FPC port, no adapter enablement."""
import hashlib
import json
from pathlib import Path
import struct
import compare_targets as native
from run_record_strings import native_values
from run_record_layout import observe
from emulator_version import engine_info
from compat.targets import TARGETS
from compat.frontend import translate, CompatibilityError
from unicorn import (Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS,
                     UC_PROT_READ, UC_PROT_EXEC, UC_HOOK_CODE)
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R4,
    UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_R9,
    UC_ARM_REG_R10, UC_ARM_REG_R11, UC_ARM_REG_SP, UC_ARM_REG_PC,
    UC_ARM_REG_LR, UC_ARM_REG_XPSR)
import apc

ROOT = native.ROOT
WORK = ROOT/'build/callback-abi-investigation'
MARKER = 0x600D0057
EXPECTED = [4,44,0,8,16,1,1,1,9,16,9,245,252,245,117,0]


def make_port(source):
    """Explicit, fixture-specific port. Never feed these replacements to user code."""
    text = source.read_text(encoding='ascii')
    text = text.replace('program CallbackABI;', 'program CallbackPort;')
    text = text.replace('type\n', 'type\n  TPByte = ^byte;\n', 1)
    text = text.replace('p : ^byte', 'p : TPByte').replace('req : ^byte', 'req : TPByte')
    # Native ^TFunction stores a code address. FPC TFunction is already a code pointer.
    for name in ['TInit', 'TSetup', 'TReady']:
        text = text.replace('^'+name, name)
    text = text.replace('CopyInit^(', 'CopyInit(')
    port = WORK/'inputs/CallbackPort.mpas'
    port.parent.mkdir(parents=True, exist_ok=True)
    port.write_bytes(text.replace('\n','\r\n').encode('ascii'))
    return port


def machine_calls(out, built, target, name, compiler=None):
    config = native.machine(target, compiler)
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(config['cpuModel'])
    for base, size in config['regions']:
        cpu.mem_map(base,size)
    image = (out/(name+'.bin')).read_bytes()
    cpu.mem_write(config['flashBase'],image)
    cpu.mem_protect(config['flashBase'],config['regions'][0][1],UC_PROT_READ|UC_PROT_EXEC)
    if compiler:
        symbols = {s['name']:s['address'] for s in built['symbols']}
        entries = {fn: symbols['_'+fn] for fn in ['InitValue','SetupValue','ReadyValue']}
    else:
        symbols = {p[2]:int(p[0],16) for line in (out/(name+'.symbols.txt')).read_text().splitlines()
                   if len(p:=line.split()) == 3}
        entries = {fn: next(v for k,v in symbols.items() if '_$$_'+fn.upper()+'$' in k)
                   for fn in ['InitValue','SetupValue','ReadyValue']}
    base,size = config['ramRegions'][0]
    stack = (base+size-32)&~7
    data = base+256
    stop = config['flashBase']+config['regions'][0][1]-16
    preserved = [UC_ARM_REG_R4,UC_ARM_REG_R5,UC_ARM_REG_R6,UC_ARM_REG_R7,
                 UC_ARM_REG_R8,UC_ARM_REG_R9,UC_ARM_REG_R10,UC_ARM_REG_R11]
    seeds = [0x44550000+i*0x010101 for i in range(len(preserved))]
    state = {}
    def code(uc, pc, size, user):
        state['instructions'] += 1
        state['minimumSp'] = min(state['minimumSp'],uc.reg_read(UC_ARM_REG_SP))
    cpu.hook_add(UC_HOOK_CODE,code)
    rows = {}
    for fn, address in entries.items():
        max_stack = 0
        digest = hashlib.sha256()
        for value in range(256):
            second = (value*73+19)&255
            cpu.mem_write(data,bytes([value,second]))
            cpu.reg_write(UC_ARM_REG_SP,stack)
            cpu.reg_write(UC_ARM_REG_XPSR,1<<24)
            cpu.reg_write(UC_ARM_REG_LR,stop|1)
            second_arg = data+1 if fn=='SetupValue' else second
            # Deliberately poison the other convention. Native uses caller stack
            # slots; FPC uses R0/R1 for these signatures. Merely filling both
            # locations would conceal the ABI incompatibility under investigation.
            cpu.mem_write(stack, struct.pack('<II', data if compiler else 0xDEAD0000,
                                             second_arg if compiler else 0xBEEF0000))
            cpu.reg_write(UC_ARM_REG_R0,0xDEAD0000 if compiler else data)
            cpu.reg_write(UC_ARM_REG_R1,0xBEEF0000 if compiler else second_arg)
            for reg,seed in zip(preserved,seeds):
                cpu.reg_write(reg,seed)
            state.update(instructions=0,minimumSp=stack)
            cpu.emu_start(address|1,stop,count=2000)
            assert cpu.reg_read(UC_ARM_REG_PC)==stop,(target.name,fn,'did not return')
            expected = value^second if fn=='InitValue' else ((value+second)&255 if fn=='SetupValue' else value)
            result = cpu.reg_read(UC_ARM_REG_R0)
            assert result == expected, (target.name,name,fn,value,second,result,expected)
            assert cpu.reg_read(UC_ARM_REG_SP) == stack
            assert [cpu.reg_read(reg) for reg in preserved] == seeds,(target.name,name,fn,'callee-saved registers')
            memory = bytes(cpu.mem_read(data,2))
            assert memory == bytes([expected if fn=='InitValue' else value,second])
            max_stack = max(max_stack,stack-state['minimumSp'])
            digest.update(struct.pack('<III',value,second,result))
        rows[fn] = {'calls':256,
                    'argumentLocations':('caller [SP], [SP+4] (first only for ReadyValue)' if compiler
                                         else 'R0, R1 (R0 only for ReadyValue)'),
                    'otherConventionPoisoned':True,
                    'returnRegister':'R0; full value is zero-extended Byte',
                    'preserved':'R4-R11 and SP', 'inputStackAlignment':8,
                    'maximumObservedStackBytes':max_stack,'resultsSha256':digest.hexdigest()}
    return rows


def main():
    source = ROOT/'tests/fixtures/CallbackABI.mpas'
    try:
        translate(source.read_text(encoding='ascii'),str(source))
    except CompatibilityError as exc:
        assert exc.code == 'MP018'
        rejection = {'code':exc.code,'line':exc.line}
    else:
        raise AssertionError('Investigation must not silently enable callbacks')
    port = make_port(source)
    report = {'status':'running','hardwareTested':False,'emulator':engine_info(),
              'scope':'Three exact USB-style signatures. Native ^procedural-type vs explicitly ported FPC procedural variables. No automatic adapter support or closed-library ABI compatibility claim.',
              'sourceSha256':native.sizes.sha(source), 'portSha256':native.sizes.sha(port),
              'scriptSha256':native.sizes.sha(Path(__file__)),
              'fpcSha256':native.sizes.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
              'currentAdapterRejection':rejection, 'expected':EXPECTED,'targets':{}}
    try:
        native.WORK = WORK/'native'
        for target in TARGETS.values():
            compiler = native.prepare_native(target)
            out,built = native.build_native(compiler,target,source,[])
            values = native_values(out,built,target,compiler,source.stem,len(EXPECTED),MARKER)
            assert values == EXPECTED,(target.name,'native',values)
            row = report['targets'][target.name] = {
                'nativeValues':values,'nativeInputs':built['inputHashes'],
                'nativeBinSha256':built['sha256'],'nativeCalls':machine_calls(out,built,target,source.stem,compiler),
                'profiles':{}}
            for profile in ['debug','release']:
                out = WORK/target.name/profile
                built = apc.build(port,[],out,profile,target=target.name)
                values,stats = observe(out,port.stem,len(EXPECTED),MARKER,target)
                assert values == EXPECTED,(target.name,profile,values)
                calls = machine_calls(out,built,target,port.stem)
                assert all(calls[fn]['resultsSha256']==row['nativeCalls'][fn]['resultsSha256'] for fn in calls)
                row['profiles'][profile] = {'values':values,'binSha256':built['sha256'],
                                           'execution':stats,'calls':calls}
            print(target.name,'callback layout/calls and 768 machine-entry cases per build passed',flush=True)
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc)
        raise
    finally:
        (ROOT/'reports/callback-abi-investigation.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':main()
