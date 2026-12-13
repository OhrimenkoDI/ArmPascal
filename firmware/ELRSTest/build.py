"""Compile an isolated work copy with the locally installed mikroPascal."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile


PROJECT = Path(__file__).resolve().parent
OUTPUT_ROOT = PROJECT.parents[1] / 'build' / 'elrs-mikropascal'
DEFAULT_MIKRO = Path(os.environ.get('PUBLIC', r'C:\Users\Public')) / (
    'Documents/Mikroelektronika/mikroPascal PRO for ARM'
)


def main():
    mikro = Path(os.environ.get('MIKROPASCAL_ARM', DEFAULT_MIKRO)).resolve()
    compiler = mikro / 'mPARM.exe'
    if not compiler.is_file():
        raise SystemExit(f'mPARM.exe not found: {compiler}')

    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    output = Path(tempfile.mkdtemp(prefix='build-', dir=OUTPUT_ROOT))
    sources = sorted(PROJECT.glob('*.mpas')) + sorted((PROJECT / 'USB').glob('*.mpas'))
    for source in [PROJECT / 'ELRSTest.mppar', PROJECT / 'ELRSTest.cfg', PROJECT / 'CLI.cfg', *sources]:
        target = output / source.relative_to(PROJECT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)

    # mPARM also resolves and rebuilds units relative to its executable.
    # Give it a private tool directory so the installation stays read-only.
    tool = output / 'tool'
    definitions = tool / 'Defs'
    libraries = tool / 'Uses' / 'ST M7'
    definitions.mkdir(parents=True, exist_ok=True)
    libraries.mkdir(parents=True, exist_ok=True)
    for source in [compiler, *mikro.glob('*.dll')]:
        shutil.copy2(source, tool / source.name)
    for suffix in ('.mpas', '.mlk', '.emcl'):
        device_file = 'STM32H743VI' + suffix
        shutil.copy2(mikro / 'Defs' / device_file, definitions / device_file)
    for source in (mikro / 'Uses' / 'ST M7').iterdir():
        if source.suffix.lower() in ('.mpas', '.emcl'):
            shutil.copy2(source, libraries / source.name)

    flags = ['-MSF', '-DBG', '-pSTM32H743VI', '-LHF', '-BIN', '-Y', '-DL',
             '-SSA', '-RA', '-O11111114', '-fo400']
    paths = [definitions, libraries, output, output / 'USB']
    argv = [str(tool / compiler.name), *flags, '-N' + str(output / 'ELRSTest.mppar'),
            *('-SP' + str(path) + '\\' for path in paths),
            '__Lib_Math.emcl', '__Lib_MathDouble.emcl', '__Lib_Delays.emcl',
            '__Lib_System_H7xx.emcl', '__Lib_GPIO_32H7xx_Defs.emcl',
            '__Lib_GPIO_32H7xx.emcl',
            *(str(source.relative_to(PROJECT)) for source in sources)]
    with (output / 'compile.log').open('wb') as log:
        run = subprocess.run(argv, cwd=output, stdout=log, stderr=subprocess.STDOUT, timeout=90)
    image = output / 'ELRSTest.bin'
    log_path = output / 'compile.log'
    log_text = log_path.read_text(encoding='cp1251', errors='replace')
    if (run.returncode != 0 or 'Project Linked Successfully' not in log_text
            or not image.is_file() or image.stat().st_size == 0):
        raise SystemExit(f'mPARM failed ({run.returncode}). See {log_path}')
    print(image)


if __name__ == '__main__':
    main()
