"""Compare plain records plus unrelated legacy strings on six ARM profiles."""
import json
import struct
import compare_targets as native
from arm_emulator import execute_target
from emulator_version import engine_info
from compat.targets import TARGETS
import apc
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_MEM_WRITE, UC_PROT_READ, UC_PROT_EXEC
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_XPSR

ROOT = native.ROOT
WORK = ROOT/'build/record-string-tests'
MARKER = 0x600D0024
COUNT = 24


def native_values(out, built, target, compiler, name, count, marker):
    config = native.machine(target, compiler)
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(config['cpuModel'])
    for base, size in config['regions']: cpu.mem_map(base, size)
    for base, size in config['ramRegions']: cpu.mem_write(base, b'\xa5'*size)
    data = (out/(name+'.bin')).read_bytes()
    cpu.mem_write(config['flashBase'], data)
    cpu.mem_protect(config['flashBase'], config['regions'][0][1], UC_PROT_READ | UC_PROT_EXEC)
    sp, reset = struct.unpack('<II', data[:8])
    cpu.reg_write(UC_ARM_REG_SP, sp)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    address = next(s['address'] for s in built['symbols'] if s['name'] == '_Results')
    done = []
    def hook(uc, access, addr, size, value, user):
        if addr == address+count*4 and value == marker:
            done.append(True)
            uc.emu_stop()
    cpu.hook_add(UC_HOOK_MEM_WRITE, hook)
    cpu.emu_start(reset, 0, count=2000000)
    assert done, (target.name, name, 'native probe did not finish')
    return list(struct.unpack('<'+str(count)+'I', cpu.mem_read(address, count*4)))


def main():
    source = ROOT/'tests/fixtures/RecordStringProbe.mpas'
    report = {'status':'running', 'hardwareTested':False, 'emulator':engine_info(),
              'probeSha256':native.sizes.sha(source), 'targets':{},
              'scope':'Plain and nested numeric records coexist with independent legacy strings; string fields remain rejected'}
    try:
        native.WORK = WORK/'native'
        for target in TARGETS.values():
            compiler = native.prepare_native(target)
            out, built = native.build_native(compiler, target, source, [], libraries=['__Lib_String.emcl'])
            values = native_values(out, built, target, compiler, source.stem, COUNT, MARKER)
            assert values[7:] == [9,13,3,3,65,67,0,90,8,49,68,0,171,205,0xffffffff,4660,239], values
            row = {'nativeValues':values, 'nativeBinSha256':built['sha256'],
                   'nativeInputs':built['inputHashes'], 'profiles':{}}
            report['targets'][target.name] = row
            for profile in ['debug','release']:
                result_out = WORK/target.name/profile
                result = apc.build(source, [], result_out, profile, target=target.name)
                actual, stats = execute_target(result_out, source.stem, COUNT, MARKER, target)
                assert actual == values, (target.name, profile, actual, values)
                row['profiles'][profile] = {'values':actual, 'binSha256':result['sha256'],
                    'flashBytes':result['flashBytes'], 'staticRamBytes':result['staticRamBytes'],
                    'execution':stats}
            print(target.name, COUNT, 'native matches per profile', flush=True)
        report['status'] = 'passed'
    except Exception as exc:
        report['status'] = 'failed'
        report['error'] = str(exc)
        raise
    finally:
        (ROOT/'reports/record-string-tests.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__ == '__main__': main()
