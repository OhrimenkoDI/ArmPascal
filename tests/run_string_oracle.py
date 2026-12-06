"""Compile an isolated string probe with installed MikroE, then execute in Unicorn.

Compiler outputs stay in repository/build; the measured reference goes to reports.
No legacy project or real MCU is touched.
"""
from pathlib import Path
import hashlib
import json
import re
import shutil
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'tmp/testdeps'))
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_XPSR

IDE = Path(r'C:\Users\Public\Documents\Mikroelektronika\mikroPascal PRO for ARM')


def main():
    source = ROOT/'tests/fixtures/StringProbe.mpas'
    out = ROOT/'build/string-oracle'
    out.mkdir(parents=True, exist_ok=True)
    # MikroE may rebuild library caches alongside library sources. Use a private
    # copy of the compiler, device definition and libraries for every output.
    local_ide = out/'compiler'
    (local_ide/'Defs').mkdir(parents=True, exist_ok=True)
    (local_ide/'Uses/ST M0').mkdir(parents=True, exist_ok=True)
    for item in [IDE/'mPARM.exe', *IDE.glob('*.dll')]:
        dest = local_ide/item.name
        shutil.copy2(item, dest)
    for item in (IDE/'Uses/ST M0').iterdir():
        if item.is_file(): shutil.copy2(item, local_ide/'Uses/ST M0'/item.name)
    for suffix in ['.mlk', '.mpas']:
        name = 'STM32G030F6_Experimental'+suffix
        shutil.copy2(IDE/'Defs'/name, local_ide/'Defs'/name)
    copied = out/source.name
    copied.write_bytes(source.read_bytes())
    project = out/'StringProbe.mppar'
    project.write_bytes(b'[DEVICE]\r\nName=STM32G030F6_Experimental\r\nClock=16000000\r\n[FILES]\r\nFile0=StringProbe.mpas\r\nCount=1\r\n')
    for extension in ['bin', 'hex', 'lst']: (out/('StringProbe.'+extension)).unlink(missing_ok=True)
    args = [str(local_ide/'mPARM.exe'), '-RA', '-MSF', '-DBG', '-LHF', '-BIN',
            '-pSTM32G030F6_Experimental', '-fo16', '-N'+str(project)]
    args += ['-SP'+str(p)+'\\' for p in [local_ide/'Defs', local_ide/'Uses/ST M0', out]]
    args += ['__Lib_Math.emcl', '__Lib_MathDouble.emcl', '__Lib_Delays.emcl',
             '__Lib_System_G0xx.emcl', '__Lib_GPIO_G0xx_Defs.emcl',
             '__Lib_GPIO_G0xx.emcl', '__Lib_Conversions.emcl', copied.name]
    completed = subprocess.run(args, cwd=out, capture_output=True, timeout=90)
    log = (completed.stdout+completed.stderr).decode('cp1251', errors='replace').replace('\x00', '')
    (out/'compiler.log').write_text(log, encoding='utf-8')
    print('\n'.join(log.splitlines()[-24:]))
    if completed.returncode or 'Project Linked Successfully' not in log:
        raise RuntimeError('MikroE string probe did not compile')
    listing = (out/'StringProbe.lst').read_text(encoding='cp1251')
    match = re.search(r'^(0x[0-9A-Fa-f]+)\s+\[\d+\]\s+_?Results\b', listing, re.M | re.I)
    if not match:
        print(listing[-5000:])
        raise RuntimeError('Cannot find Results address in listing')
    result_address = int(match[1], 16)
    image = (out/'StringProbe.bin').read_bytes()
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    for address, size in [(0x08000000, 0x10000), (0x20000000, 0x2000),
                          (0x40000000, 0x30000), (0x50000000, 0x10000), (0xE000E000, 0x2000)]:
        cpu.mem_map(address, size)
    cpu.mem_write(0x08000000, image)
    sp, reset = struct.unpack('<II', image[:8])
    cpu.reg_write(UC_ARM_REG_SP, sp)
    cpu.reg_write(UC_ARM_REG_XPSR, 1 << 24)
    done = []
    def observe(uc, access, address, size, value, user):
        if address == result_address+34*4 and value == 0x600D0003:
            done.append(True)
            uc.emu_stop()
    cpu.hook_add(UC_HOOK_MEM_WRITE, observe)
    cpu.emu_start(reset, 0, count=500000)
    assert done, 'Type probe did not reach completion marker'
    values = list(struct.unpack('<34I', cpu.mem_read(result_address, 34*4)))
    report = {'compiler': 'installed mikroPascal PRO for ARM',
              'compilerSha256': hashlib.sha256((local_ide/'mPARM.exe').read_bytes()).hexdigest(),
              'probeSha256': hashlib.sha256(source.read_bytes()).hexdigest(),
              'target': 'STM32G030F6_Experimental', 'hardwareTested': False,
              'values': values, 'status': 'passed'}
    (ROOT/'reports/string-oracle.json').write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__': main()
