"""Translate the supported arguments of a mikroPascal ARM project build."""

from decimal import Decimal
from configparser import Error as ProjectSyntaxError
from pathlib import Path
import re

from .project import read_project, sha256


STRUCTURAL = {'-MSF', '-DBG', '-LHF', '-BIN', '-RA'}
VENDOR_FLAGS = {'-Y', '-DL', '-SSA', '-O11111114'}
VENDOR_LIBRARIES = {
    '__lib_math.emcl', '__lib_mathdouble.emcl', '__lib_delays.emcl', '__lib_system_4xx.emcl',
    '__lib_gpio_32f401x_defs.emcl', '__lib_gpio_32f4x1.emcl', '__lib_string.emcl',
    '__lib_conversions.emcl', '__lib_trigon.emcl', '__lib_button.emcl',
    '__lib_i2c_32f4x1_123.emcl', '__lib_uart_126.emcl',
}
VALUES = ('-FO', '-SP', '-N', '-P')


def parse_mparm(argv, *, fpc_settings=False, exclude_units=()):
    values, search, flags, vendor_flags, libraries, sources, plds = {}, [], [], [], [], [], []

    omitted = []

    def fail(message):
        raise ValueError(f'MPARM001: {message}')

    index = 0
    while index < len(argv):
        arg = argv[index]
        index += 1
        upper = arg.upper()
        if upper in STRUCTURAL:
            flags.append(upper)
        elif upper == '-UICD':
            if not fpc_settings:
                fail('-UICD requires --fpc-settings to omit MikroE hardware debugger mode')
            if upper not in omitted:
                omitted.append(upper)
        elif upper in VENDOR_FLAGS:
            vendor_flags.append(upper)
        elif upper.startswith('-PF'):
            fail('Use -N with a .mppar path')
        elif upper.startswith(VALUES):
            option = next(option for option in VALUES if upper.startswith(option))
            value = arg[len(option):]
            if not value:
                if index == len(argv) or argv[index].startswith('-'):
                    fail(f'Missing value for {option}')
                value = argv[index]
                index += 1
            value = value.strip('"')
            if not value:
                fail(f'Missing value for {option}')
            if option == '-SP':
                search.append(Path(value).resolve())
            else:
                if option in values:
                    fail(f'Duplicate option {option}')
                values[option] = value
        else:
            suffix = Path(arg.replace('\\', '/')).suffix.casefold()
            if arg.startswith('-'):
                fail(f'Unsupported option {arg}')
            if suffix in ('.mpas', '.pas'):
                sources.append(arg)
            elif suffix == '.pld':
                plds.append(arg)
            elif suffix == '.emcl':
                if Path(arg.replace('\\', '/')).name.casefold() not in VENDOR_LIBRARIES:
                    fail(f'No project migration rule for vendor library {arg}')
                libraries.append(arg)
            else:
                fail(f'Unsupported input {arg}')

    if '-N' not in values or Path(values['-N']).suffix.casefold() != '.mppar':
        fail('Expected -N with a .mppar project path')
    if (vendor_flags or libraries) and not fpc_settings:
        detail = ', '.join(vendor_flags + libraries)
        fail(f'Options and libraries specific to mPARM require --fpc-settings: {detail}')
    project = Path(values['-N']).resolve()
    try:
        before = project.read_bytes()
        cfg = read_project(project)
        changed = project.read_bytes() != before
    except OSError as exc:
        fail(f'Cannot read -N project {project}: {exc.strerror or exc}')
    except (ProjectSyntaxError, ValueError) as exc:
        fail(f'{project}: {exc}')
    if changed:
        fail('The .mppar changed while reading the command')
    if '-P' in values and values['-P'].upper() != cfg['target'].upper():
        fail(f"-P {values['-P']} differs from the project device {cfg['target']}")

    oscillator_hz = None
    if '-FO' in values:
        mhz = values['-FO']
        if not re.fullmatch(r'\d{1,4}(?:\.\d{1,6})?', mhz):
            fail(f'Invalid MHz value for -FO: {mhz}')
        oscillator_hz = int(Decimal(mhz) * 1_000_000)
        if oscillator_hz <= 0 or oscillator_hz != cfg['clockHz']:
            fail(f"-FO {mhz} MHz differs from the project clock {cfg['clockHz']} Hz")

    def canonical(name):
        return (project.parent / name.replace('\\', '/')).resolve().as_posix().casefold()

    excluded = {canonical(name) for name in exclude_units}
    listed = [canonical(name) for name in cfg['files']]
    retained = [name for name in listed if name not in excluded]
    if sources and [canonical(name) for name in sources] not in (listed, retained):
        fail('Positional Pascal files must match the order of the project sources')
    flags_files = []
    for name in plds:
        candidates = [directory / name.replace('\\', '/') for directory in [project.parent, *search]]
        selected = next((path.resolve() for path in candidates if path.is_file()), None)
        if selected is None:
            fail(f'PLD file not found: {name}')
        flags_files.append(selected)
    metadata = {'projectSha256': sha256(before), 'deviceOption': values.get('-P'), 'clockOptionHz': oscillator_hz,
                'translatedFlags': flags, 'positionalSources': sources, 'vendorOptionsReplaced': vendor_flags,
                'vendorLibrariesReplaced': libraries}
    if omitted:
        metadata['vendorOptionsOmitted'] = omitted
    return project, search, flags_files, metadata
