"""Build the Object Pascal STM32G030F6 proof with the local FPC fork."""
from pathlib import Path
import json
import os
import struct
import subprocess

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'build'
PLUGINS = Path(r'C:\ST\STM32CubeIDE_2.1.0\STM32CubeIDE\plugins')

def gnu_bin():
    override = os.environ.get('ARM_GNU_BIN')
    if override:
        return Path(override)
    matches = sorted(PLUGINS.glob('*externaltools.gnu-tools-for-stm32.*/tools/bin'))
    if not matches:
        raise SystemExit('Set ARM_GNU_BIN to the folder containing arm-none-eabi-as.exe.')
    return matches[-1]

def run(args):
    p = subprocess.run([str(x) for x in args], cwd=OUT, capture_output=True, text=True)
    with (OUT / 'build.log').open('a', encoding='utf-8') as log:
        log.write(subprocess.list2cmdline([str(x) for x in args]) + '\n' + p.stdout + p.stderr)
    print(p.stdout, end='')
    if p.returncode:
        raise SystemExit(p.stderr or f'Command failed: {p.returncode}')
    return p.stdout

def main():
    OUT.mkdir(exist_ok=True)
    (OUT / 'build.log').write_text('', encoding='utf-8')
    bin_dir = gnu_bin()
    run([bin_dir/'arm-none-eabi-as.exe', '-mcpu=cortex-m0plus', '-mthumb',
         '-o', OUT/'startup.o', ROOT/'board/startup.s'])
    common = [ROOT/'source/compiler/ppcrossarm.exe', '-n', '-Tembedded', '-CpARMV6M',
         '-O2', '-CX', '-XX', '-g', '-gw2',
         '-FD'+str(bin_dir), '-XParm-none-eabi-',
         '-Fu'+str(ROOT/'source/rtl/units/arm-embedded'),
         '-Fu'+str(OUT), '-Fo'+str(OUT), '-FU'+str(OUT), '-FE'+str(OUT)]
    # FPC 3.2.2 auto-adds the controller unit even to itself when -Wp is used.
    # Build the support unit first without -Wp, as the upstream RTL does.
    run(common + ['-B', '-Ur', ROOT/'board/stm32g030.pp'])
    run(common + ['-WpSTM32G030F6', '-oOopBlink', ROOT/'examples/OopBlink.pp'])
    for fmt, ext in [('binary','bin'), ('ihex','hex')]:
        run([bin_dir/'arm-none-eabi-objcopy.exe', '-O', fmt, 'OopBlink.elf', 'OopBlink.'+ext])
    listing = run([bin_dir/'arm-none-eabi-objdump.exe', '-h', 'OopBlink.elf'])
    (OUT/'OopBlink.disasm.txt').write_text(subprocess.check_output(
        [str(bin_dir/'arm-none-eabi-objdump.exe'), '-d', str(OUT/'OopBlink.elf')], text=True))
    nm = subprocess.check_output([str(bin_dir/'arm-none-eabi-nm.exe'), '-n',
                                  str(OUT/'OopBlink.elf')], text=True)
    (OUT/'OopBlink.symbols.txt').write_text(nm)
    symbols = {parts[2]: int(parts[0],16) for line in nm.splitlines()
               if len(parts := line.split()) == 3}
    image = (OUT/'OopBlink.bin').read_bytes()
    vectors = struct.unpack('<48I', image[:192])
    assert 192 < len(image) <= 32768, 'Flash size mismatch'
    assert vectors[0] == 0x20002000, 'Initial SP mismatch'
    assert vectors[1] == (symbols['_START'] | 1), 'Reset vector mismatch'
    assert vectors[15] == (symbols['SysTick_Handler'] | 1), 'SysTick vector mismatch'
    for ptr in vectors[1:]:
        assert ptr == 0 or (ptr & 1 and 0x08000000 <= ptr < 0x08000000+len(image))
    assert symbols['_data'] == 0x20000000
    assert symbols['_bss_end'] <= 0x20001C00, 'Less than 1 KB available for stack'
    report = dict(compiler='Free Pascal 3.2.2 + local STM32G030F6 target',
                  target='ARMv6-M / STM32G030F6P6', flash_image_bytes=len(image),
                  static_ram_bytes=symbols['_bss_end']-0x20000000,
                  free_ram_before_stack=0x20002000-symbols['_bss_end'],
                  initial_sp=hex(vectors[0]), reset=hex(vectors[1]),
                  image_checks='passed', hardware_tested=False)
    (OUT/'validation.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report, indent=2))

if __name__ == '__main__':
    main()
