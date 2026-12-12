"""Build the ordinary Pascal counterpart to the local MiniSTM32H743 ASM benchmark.
No physical access. Keep the unmodified C harness and its checks for both builds.
"""
import hashlib
import json
from pathlib import Path
import re
import runpy
import shutil

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT/'examples/MiniSTM32H743/cycle_benchmark'
OUT = ROOT/'build/h743-pascal-cycles'
KERNEL = ROOT/'tests/fixtures/mini_h743_pascal/flash_verify.pas'


def separate(env, module, gnu, reference):
    # Reuse the exact same measured C routine and entry point.
    dst = OUT/'separate'
    dst.mkdir(exist_ok=True)
    env['simulate'].__globals__['OUT'] = dst
    rtl = env['ensure_compact_rtl'](module, 'ARMV7EM', 'VFPV3_D16', eabi=True)
    fpc = ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'
    run = env['run']
    run([fpc, '-n', '-B', '-Tembedded', '-CpARMV7EM', '-CfVFPV3_D16', '-CaEABI', '-O2',
         '-CX', '-dSEPARATE_DSB', '-FD'+str(gnu), '-XParm-none-eabi-', '-Fu'+str(rtl),
         '-FU'+str(dst), KERNEL], dst, dst/'fpc.log')
    elf = dst/'cycle-bench.elf'
    run([gnu/'arm-none-eabi-gcc.exe', *env['FLAGS'], '-nostdlib', '-T', APP/'ram.ld',
         '-Wl,--gc-sections', OUT/'entry.o', OUT/'bench.o', 'flash_verify.o', '-o', elf],
        dst, dst/'link.log')
    run([gnu/'arm-none-eabi-objcopy.exe', '-O', 'binary', elf, 'cycle-bench.bin'], dst)
    code = (dst/'cycle-bench.bin').read_bytes()
    dump = run([gnu/'arm-none-eabi-objdump.exe', '-d', elf], dst)
    (dst/'cycle-bench.disasm.txt').write_bytes(dump.encode('ascii'))
    symbols = {}
    for line in run([gnu/'arm-none-eabi-nm.exe', '-n', '-S', elf], dst).splitlines():
        m = re.fullmatch(r'([0-9a-f]+)(?: ([0-9a-f]+))? [A-Za-z] (\S+)', line)
        if m:
            symbols[m[3]] = int(m[1], 16), int(m[2] or '0', 16)
    assert symbols['Results'][1] == env['RESULTS'].size
    assert env['BASE']+len(code) <= symbols['Results'][0] < env['LIMIT']-8192
    result = dict(elfSha256=env['sha'](elf), binSha256=hashlib.sha256(code).hexdigest(),
                  codeBytes=len(code), resultAddress=hex(symbols['Results'][0]),
                  resultBytes=symbols['Results'][1], simulated=True)
    for name in ('VerifyFlashRange', 'VerifyFlashRangeC', 'DataBarrier'):
        address = symbols[name][0]
        size = max(s for a, s in symbols.values() if a == address)
        offset = address-env['BASE']
        assert size > 0 and offset >= 0 and offset+size <= len(code)
        body = code[offset:offset+size]
        result[name] = dict(address=hex(address), size=size, sha256=hashlib.sha256(body).hexdigest())
        if name == 'DataBarrier':
            assert body.startswith(bytes.fromhex('bf f3 4f 8f 70 47')), body.hex()
        if name == 'VerifyFlashRangeC':
            assert result[name] == reference[name]
    addr = symbols['DataBarrier'][0]
    assert re.search(rf'\bbl\s+{addr:08x}\b', dump)
    env['simulate'](symbols)
    env['write_json'](dst/'result.json', result)
    print(json.dumps(result, indent=2))


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    env = runpy.run_path(str(APP/'run.py'))
    module = env['backend']()
    gnu = Path(module.tools({'root': ROOT})['armGnuBin'])
    OUT.mkdir(parents=True, exist_ok=True)
    with module.project_lock(OUT):
        here = OUT/'cycle_benchmark'
        support = OUT/'support'
        for directory in (here, support):
            directory.mkdir(exist_ok=True)
        for file in ('bench.c', 'entry.s', 'ram.ld'):
            shutil.copyfile(APP/file, here/file)
        shutil.copyfile(KERNEL, support/KERNEL.name)
        env['build'].__globals__.update(OUT=OUT, HERE=here)
        elf, symbols = env['build'](gnu, module, env['CUBE'])
        env['simulate'](symbols)
        binary = OUT/'cycle-bench.bin'
        code = binary.read_bytes()
        result = dict(elfSha256=env['sha'](elf), binSha256=hashlib.sha256(code).hexdigest(),
                      codeBytes=len(code), resultAddress=hex(symbols['Results'][0]),
                      resultBytes=symbols['Results'][1], simulated=True)
        for name in ('VerifyFlashRange', 'VerifyFlashRangeC'):
            address = symbols[name][0]
            size = max(s for a, s in symbols.values() if a == address)
            offset = address-env['BASE']
            assert size > 0 and offset >= 0 and offset+size <= len(code)
            result[name] = dict(address=hex(address), size=size,
                                sha256=hashlib.sha256(code[offset:offset+size]).hexdigest())
        result['inputs'] = {p.relative_to(ROOT).as_posix(): env['sha'](p)
                            for p in (KERNEL, APP/'bench.c', APP/'entry.s', APP/'ram.ld', APP/'run.py')}
        env['write_json'](OUT/'result.json', result)
        print(json.dumps(result, indent=2))
        separate(env, module, gnu, result)


if __name__ == '__main__':
    main()
