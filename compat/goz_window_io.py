"""Keep the verified order and width of fixed GOZ-Window GPIO and DTCM copies."""
from .eth_mmio_f767 import pin_sources

FIX = 'goz-window-compact-io'
LIBRARY = 'window-io-f767'
UNIT = 'MikroGozWindowIOF767'
SHA = '7a09e19ffa6380a4c4c4b44528cbf3f8a40d3a377694244d4f8e482d4f4e7c7b'


def fail(message):
    raise ValueError(f'FIX001: {FIX} {message}')


def plan(inputs, texts, edits, applied):
    from .fixes import fixed_width_edit
    matches = pin_sources(inputs, texts, {'uperf':SHA}, fail)
    path, = (p for p in inputs if str(p) == matches['uperf'])
    source = path.read_bytes().decode('cp1251')
    start = source.index('  InpPhys.0  := fXP1_I1;')
    stop = source.index('  InpPhys.31 := WinControl.15;',start) + len('  InpPhys.31 := WinControl.15;')
    out = source.index('  fXP9_O1  := OutPhys.0;',stop)
    end = source.index('  WinState.15 := OutPhys.31;',out) + len('  WinState.15 := OutPhys.31;')
    # Fit the single call on the first statement line and blank the rest.
    edits.setdefault(path,[]).extend((
        fixed_width_edit(source,start,stop,(' APCSampleWindowInputs;',)),
        fixed_width_edit(source,out,end,(' APCDriveWindowOutputs;',)),
    ))
    applied.append({'id':FIX,'version':1,'stage':'before-preprocess','source':str(path),'sha256':SHA,
                    'behavior':'Factor the fixed input and output copies without changing ordered MMIO or DTCM access'})


def verify(applied, libraries, target, flags):
    present = any(f['id'] == FIX for f in applied)
    if present != (LIBRARY in libraries):
        fail(f'requires {FIX} and {LIBRARY} together')
    profiles = {name for name in flags if name.startswith('w') and name[1:].isdigit()}
    if present and (target != 'STM32F767ZI' or profiles != {'w7'}):
        fail('requires the checked STM32F767ZI W7 configuration')
