"""Copy an in-place verified G030 EABI runtime to a new directory without compiling."""
import argparse
import json
import os
from pathlib import Path
import runpy
import stat
import subprocess
import tempfile
import zipfile


RTL = runpy.run_path(str(Path(__file__).with_name('build_embedded_rtl.py')))
require = RTL['require']
CONFIG = 'compiler-args.json'
MANIFEST = 'rtl-result.json'
FILES = (*RTL['ARTIFACTS'], CONFIG, MANIFEST)
# Exact metadata fingerprints exercised by check_g030_rtl_copy.py. These include
# the compiler, assembler, source revision, RTL builder and ARMV6M/SOFT/EABI.
OBJCOPY = 'd2e446513bbce401d18e5c6186c2d5cc3125f3570c0e883ce79db62861bd0f1a'
BARE = 'ee826f3dbb1a6b34f17bface9ded5d2b93a30cbe1f7fca92231682c1d75d9084'
BOTH = '0d36ba9f8f87b5e5ca168168b01933cbb96ad998beca717a9aac79517dc69c82'
D195_CURRENT = 'eab1b7e00202e34594d7589a5660cb49561e52803e8681cb805c6fdfe0980da4'
OBJCOPY_CURRENT = 'd64ccb4acf1dd647dbe1f48cc3387da0b1ffb4f5c17de9c951275f56e15564cb'
VERIFIED = {
    'fd17f020168afef9bf7eab291fa1a86e462127a0bee130a6af98c9a175b00e56',  # archived D195
    '914dade746f1e49d41fb08bab88df31beb6cdbd4922a861410b59c7928f24d38',  # rebuilt D195
    OBJCOPY, BARE, BOTH, D195_CURRENT, OBJCOPY_CURRENT,
}


def unique(pairs):
    data = {}
    for key, value in pairs:
        require(key not in data, 'Duplicate manifest key: '+key)
        data[key] = value
    return data


def snapshot(folder):
    require({p.name for p in folder.iterdir()} == set(FILES), 'Unexpected or missing RTL files')
    contents = {}
    for name in FILES:
        path = folder/name
        info = path.lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and path.resolve() == path,
                'Expected a separate regular file: '+str(path))
        contents[name] = path.read_bytes()
    data = json.loads(contents[MANIFEST], object_pairs_hook=unique)
    require(isinstance(data, dict) and data.get('disabledFeatures') == ['RESOURCES'],
            'Expected compact RTL manifest')
    return contents


def copy_units(source, output, compiler, gnu_bin):
    source = source.resolve(strict=True)
    compiler = compiler.resolve(strict=True)
    stamp = compiler.with_name('build.json')
    manifest = stamp.read_bytes()
    tool = json.loads(manifest, object_pairs_hook=unique)
    require(isinstance(tool, dict), 'Expected compiler manifest')
    require(output.name not in ('', '.', '..'), 'Expected new directory name')
    output = output.parent.resolve(strict=True)/output.name
    require(not os.path.lexists(output), 'Destination already exists: '+str(output))
    require(not output.resolve().is_relative_to(source), 'Destination inside source RTL')
    original = snapshot(source)
    args = argparse.Namespace(target='STM32G030F6', fpu='auto', compiler=compiler,
                              verify=source, gnu_bin=gnu_bin)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix='.rtl-') as name:
        work = Path(name)
        identity = RTL['metadata'](args, work/'before')
        inputs, fingerprint, gnu = identity
        RTL['verify'](source, *identity)
        require(fingerprint in VERIFIED, 'Unverified G030 toolchain fingerprint')
        require(tool.get('objcopyPaths', False) == (fingerprint in (OBJCOPY, OBJCOPY_CURRENT, BOTH)),
                'Compiler linker patch selection mismatch')
        require(tool.get('thumbBareArgs', False) == (fingerprint in (BARE, BOTH)),
                'Compiler patch selection mismatch')
        stage = work/'units'
        stage.mkdir()
        # The RTL commands describe original build provenance. Keep them byte-for-byte.
        for filename, contents in original.items():
            if filename != CONFIG:
                (stage/filename).write_bytes(contents)
        (stage/CONFIG).write_bytes(RTL['config'](inputs, gnu, stage))
        RTL['verify'](stage, *identity)
        require(snapshot(source) == original, 'Source RTL changed while copying')
        require(RTL['metadata'](args, work/'after') == identity and stamp.read_bytes() == manifest,
                'Toolchain changed while copying')
        (stage/CONFIG).write_bytes(RTL['config'](inputs, gnu, output))
        require(not os.path.lexists(output), 'Destination appeared while copying')
        stage.rename(output)
    return RTL['verify'](output, *identity)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for name in ('source', 'output', 'compiler', 'gnu-bin'):
        parser.add_argument('--'+name, type=Path, action='append', required=name != 'gnu-bin')
    options = parser.parse_args()
    args = {}
    for key, values in vars(options).items():
        if values and len(values) != 1:
            parser.error('Repeated option --'+key.replace('_', '-'))
        args[key] = values[0] if values else os.getenv('ARM_GNU_BIN')
    try:
        result = copy_units(**args)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, zipfile.BadZipFile) as exc:
        parser.exit(1, f'RTL copy failed: {exc}\n')
    print(result)


if __name__ == '__main__':
    main()
