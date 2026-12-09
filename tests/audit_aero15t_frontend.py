"""Report the first compiler stop for the full pinned Aero15t source list."""

import argparse
import json
from pathlib import Path
from unittest.mock import patch

import apc
from compat import rtl
from compat.absolute_ram import bind_absolute_ram
from compat.corpus import sha, verify_snapshot
from compat.device_flags import KNOWN_PREDEFINED, predefined_flags
from compat.frontend import CompatibilityError, tokenize
from compat.includes import IncludeResolver
from compat.preprocessor import flags_from_pld, preprocess
from compat.project import build_inputs, read_source


ROOT = apc.ROOT
SNAPSHOT = ROOT/'legacy-snapshots/autonomy-20261206/Aero15t'
INCLUDES = ROOT/'legacy-snapshots/include-dependencies/3ce0184da6850537'
WORK = ROOT/'build/aero15t-frontend-current'
PROJECT = SNAPSHOT/'Aero15t.mppar'
UNITS = (SNAPSHOT/'Model/uModelData.mpas', SNAPSHOT/'Libs/uGeometry.mpas',
         SNAPSHOT/'Libs/uCRC16.mpas')
FIXES = ('ether-address-copies',)
HAL_FIXES = (
    'goz-window-hal-byte-access', 'goz-window-fillchar', 'goz-window-move',
    'goz-window-moveex', 'goz-window-hal-set', 'goz-window-dwt',
    'goz-window-scb-cache-sfr', 'goz-window-delay-cycle', 'goz-window-sqrt-f4',
    'goz-window-gpio-mmio', 'goz-window-hal-scalar-constants', 'goz-window-hal-rcc',
    'goz-window-hal-word-pointers', 'goz-window-hal-dac-scb', 'goz-window-usart-division',
    'goz-window-ether-constants', 'goz-f767-ether-casts',
)
PERIPHERAL_FIXES = (*FIXES, 'aero15t-uart5-rx', 'aero15t-uart5-sfr', 'aero15t-usart2-sfr', 'aero15t-ether-mmio', 'aero15t-crc-sfr',
                    'aero15t-spi-dma', 'goz-f767-eeprom-registers', 'goz-f767-prefix-literals', 'legacy-f767-powergraph', 'aero15t-strtofloat', 'aero15t-vector-real',
                    'aero15t-atan2', 'aero15t-position-char', 'aero15t-real-declarations',
                    'aero15t-real-to-int', 'aero15t-coordinate-table', 'aero15t-timers-init', 'aero15t-can-cycle',
                    'aero15t-compile-with', 'aero15t-modbus-counts', *HAL_FIXES)
PERIPHERALS = ('timer-registers-f767','systick-f767','gpio-f767','nvic-f767','pwm-goz-f767',
               'uart-f767','uart2-rx-dma-f767','bit-ops-f767','i2c2-f767','can1-f767','eeprom-registers-f767')


class FinishedFrontend(Exception):
    """Stop before invoking the RTL builder or ARM compiler."""


def diagnostic(profile, *, peripherals=False):
    translated = []
    original = apc.translate

    def record(text, path, *args, **kwargs):
        output = original(text, path, *args, **kwargs)
        translated.append(Path(path).relative_to(SNAPSHOT).as_posix())
        return output

    with patch.object(rtl,'ensure_compact_rtl',side_effect=FinishedFrontend), patch.object(apc,'translate',record):
        try:
            apc.build(PROJECT,UNITS,WORK/profile,profile,include_dirs=(INCLUDES,),
                      fixes=PERIPHERAL_FIXES if peripherals else FIXES,
                      libraries=PERIPHERALS if peripherals else (),
                      dtcm_layout='aero15t' if peripherals else None)
        except CompatibilityError as error:
            return {'translated':translated,'status':'stopped',
                    'source':Path(error.path).relative_to(SNAPSHOT).as_posix(),
                    'line':error.line,'column':error.column,'code':error.code,'message':error.message}
        except FinishedFrontend:
            return {'translated':translated,'status':'frontend-complete'}
    raise AssertionError('The Aero15t frontend audit should never run the ARM compiler')


def storage_checkpoint(units, flags_files, include_dirs, target):
    owner, = (path for path in units if path.stem.casefold()=='umainvar')
    flags = predefined_flags(target)
    for path in flags_files:
        flags |= flags_from_pld(read_source(path)[0], str(path))
    resolver = IncludeResolver({path.parent for path in units}, include_dirs)
    source, _ = preprocess(read_source(owner)[0],str(owner),flags,include_loader=resolver,
                           known_flags=KNOWN_PREDEFINED)
    def source_tokens(text):
        return [token for token in tokenize(text,str(owner)) if token.kind not in ('comment','space')]

    try:
        bind_absolute_ram(source_tokens(source),str(owner),target)
    except CompatibilityError as error:
        archived = {'line':error.line,'column':error.column,'code':error.code,'message':error.message}
    else:
        raise AssertionError('Expected the archived declaration boundary to stop the binder')
    assert (archived['line'],archived['column'],archived['code'])==(154,29,'MP006')
    # The control changes only the missing delimiter in memory. It still uses
    # the default DTCM binder and does not produce generated application units.
    declaration = 'tArBlockDATA = array [1..4] of tBlockDATA'
    assert source.count(declaration)==1
    control = source.replace(declaration,declaration+';')
    tokens = source_tokens(control)
    _, edits, covered, record = bind_absolute_ram(tokens,str(owner),target)
    guard, = (replacement for _,_,replacement in edits if 'SizeOf' in replacement)
    absolute = {token.line:token.start in covered for token in tokens if token.text.casefold()=='absolute'}
    assert record and list(absolute.values())==[False,False,True]
    assert 'SizeOf(tMainVar) <> 240' in guard
    return {'owner':owner.relative_to(SNAPSHOT).as_posix(),'archivedDiagnostic':archived,
            'inMemoryDelimiterControl':{'absoluteLinesCovered':absolute,'recordGuard':guard.strip()}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--peripherals',action='store_true',
                        help='Use the verified DTCM layout and existing F767 peripheral libraries')
    args = parser.parse_args()
    manifests = verify_snapshot(SNAPSHOT), verify_snapshot(INCLUDES)
    listed, flags_files, include_dirs, metadata = build_inputs(PROJECT,(),(INCLUDES,))
    assert len(listed)==31 and metadata['device']=='STM32F767ZI'
    result = {'target':metadata['device'],'manifestSha256':sha(PROJECT),'manifestSourceCount':len(listed),
              'additionalSources':{path.relative_to(SNAPSHOT).as_posix():sha(path) for path in UNITS},
              'flagsFiles':{path.relative_to(SNAPSHOT).as_posix():sha(path) for path in flags_files},
              'snapshotFiles':len(manifests[0]['files']),'includeFiles':len(manifests[1]['files']),
              'sourceFixes':list(PERIPHERAL_FIXES if args.peripherals else FIXES),'runtimeLibraries':list(PERIPHERALS) if args.peripherals else [],
              'storage':storage_checkpoint([*listed,*UNITS], flags_files, include_dirs, metadata['device']),
              'profiles':{profile:diagnostic(profile,peripherals=args.peripherals) for profile in ('release','debug')}}
    assert manifests==(verify_snapshot(SNAPSHOT),verify_snapshot(INCLUDES))
    WORK.mkdir(parents=True,exist_ok=True)
    (WORK/('peripheral-checkpoint.json' if args.peripherals else 'checkpoint.json')).write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result,indent=2))


if __name__=='__main__':
    main()
