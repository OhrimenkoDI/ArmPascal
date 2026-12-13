"""Build standalone C baselines for the native MiniSTM32H743 projects."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import sys

from build_mini_h743 import FLAGS, ROOT, SDK, CUBE, STARTUP, SUPPORT
from build_mini_h743 import backend, map_image, resource_compile_flags, run, sha, snapshot, write_json
from build_mini_h743_pascal import PROJECTS


def build(project, variant, profile, sdk, cube):
    dest = ROOT/'build'/'mini-h743-c'/project/variant/profile
    marker = dest/'result.json'
    module = backend()
    gnu = Path(module.tools({'root': ROOT})['armGnuBin'])
    gcc = gnu/'arm-none-eabi-gcc.exe'
    with module.project_lock(dest):
        marker.unlink(missing_ok=True)
        source = dest/'sdk'
        defines, includes, sources, provenance = snapshot(sdk, project, variant, source)
        startup = dest/'startup_stm32h743xx.s'
        upstream_startup = cube/STARTUP
        startup.write_bytes(upstream_startup.read_bytes())
        provenance['gccStartup'] = {'path': str(upstream_startup), 'sha256': sha(startup)}
        license_file = cube/'Drivers/CMSIS/Device/ST/STM32H7xx/LICENSE.txt'
        if license_file.is_file():
            license_copy = dest/'STM32H7xx-CMSIS-LICENSE.txt'
            license_copy.write_bytes(license_file.read_bytes())
            provenance['gccStartup']['licenseSha256'] = sha(license_copy)
        flags = [*FLAGS, '-std=gnu11', '-ffunction-sections', '-fdata-sections', '-g3',
                 '-Og' if profile == 'debug' else '-O2']
        flags.extend('-D'+define for define in defines)
        flags.extend('-I'+str(source/path) for path in includes)
        c_sources = [*(source/path for path in sources), startup, SUPPORT/'startup.c']
        if len({file.stem.casefold() for file in c_sources}) != len(c_sources):
            raise ValueError(f'{project}: duplicate resource file basename')

        def compile_c(file):
            obj = dest/(file.stem+'.o')
            run([gcc, *flags, *resource_compile_flags(project, file), '-c', file, '-o', obj],
                dest, obj.with_suffix('.log'))
            return obj

        with ThreadPoolExecutor(max_workers=min(os.cpu_count() or 1, 8)) as pool:
            objects = list(pool.map(compile_c, c_sources))
        flash = 0x90000000 if 'W25Qxx' in defines else 0x08000000
        limit = 0x800000 if flash == 0x90000000 else 0x200000
        if project == '10-FLASH_EraseProgram':
            limit = 0x40000
        linker = dest/'link.ld'
        linker.write_text((SUPPORT/'link.ld').read_text(encoding='ascii')
                          .replace('@FLASH@', hex(flash)).replace('@LENGTH@', hex(limit)),
                          encoding='ascii')
        image = dest/'c-reference.elf'
        run([gcc, *FLAGS, '-nostartfiles', '--specs=nano.specs', '--specs=nosys.specs',
             '-T', linker, '-Wl,--gc-sections', '-Wl,-Map='+str(image.with_suffix('.map')),
             *objects, '-lm', '-o', image], dest, image.with_suffix('.link.log'))
        result = map_image(gnu, dest, image, flash, limit)
        write_json(marker, {'project': project, 'variant': variant, 'profile': profile,
                            'flashBase': hex(flash), 'source': provenance, 'cReference': result,
                            'gccVersion': run([gcc, '-dumpfullversion'], dest).strip()})
        print(f'{project} / {variant} / {profile}: {result["flashBytes"]} bytes Flash, '
              f'{result["staticRamBytes"]} bytes static RAM')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', choices=(*PROJECTS, 'all'))
    parser.add_argument('--profile', choices=('debug', 'release', 'both'), default='both')
    parser.add_argument('--sdk', type=Path, default=SDK)
    parser.add_argument('--cube', type=Path, default=Path(os.environ.get('STM32CUBE_H7', CUBE)))
    args = parser.parse_args()
    projects = PROJECTS if args.project == 'all' else (args.project,)
    profiles = ('debug', 'release') if args.profile == 'both' else (args.profile,)
    try:
        for project in projects:
            for variant in PROJECTS[project]:
                for profile in profiles:
                    build(project, variant, profile, args.sdk.resolve(), args.cube.resolve())
    except (OSError, RuntimeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
