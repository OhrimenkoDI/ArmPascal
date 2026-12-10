"""Pin the W7 diagnostic math fold to the observed source, ABI and RTL."""

import hashlib
import re
from pathlib import Path


FIX = 'goz-window-startup-fp'
LIBRARY = 'startup-fp-goz-f767'
TARGET = 'STM32F767ZI'
FPU = 'VFPV3_D16'
SOURCE_SHA = '1f8dc4779f1d271a6b0c614afa417fb8723ed046c1849b545b4982ade14d9464'
MODULES = {
    'GOZWindow.mpas':SOURCE_SHA,
    'uMainConst.mpas':'ec5e40964b9aeaf8150b91f76c36f548db14c35f5adb53c9a1414d48f4b3e33d',
    'uLibProc.mpas':'12e3efdb4fcb2dc3538d3da018d65c486f51962e56acf8bc79d31020ab927169',
}
RUNTIME = {
    'libraries/stm32/MikroPowGozF767.pas':'eb424eee9f803e59b59687e3e35f22221ebc2fd14919840a9e06fdc0e225297d',
    'compat/runtime/APCGozWindowReal.pas':'af750cfb2e12f1ed7801e78d7bc2043368a97ac4877325e4e4b53d99340226c6',
    'compat/runtime/MikroDecimal.inc':'5850659bc50f6c03abbccdb0a169eb995a4f9bc0f0a0c8c0ea6a9eabe5b58e63',
}
RTL_FINGERPRINT = 'ce8ec89c0bad315f77f542b412db8e71559ef0e6cdb2cbd5c57dc5b57c337732'
FLAGS = {'extplc','w3d','w7'}
BLOCK_BEGIN = '  a:=30.0*deg;'
BLOCK_END = '  res:=pow(a,b);'
REPLACEMENT = ('  GozWindowInitFP(', '    a,n,cosa,sina,', '    rescosa,ressina,res,b);')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def source_edit(source):
    start = source.index(BLOCK_BEGIN)
    end = source.index(BLOCK_END,start)+len(BLOCK_END)
    # Keep line/column positions in the compatibility map.
    remaining = list(REPLACEMENT)

    def fill(match):
        width = len(match[0])
        if remaining and len(remaining[0]) <= width:
            return remaining.pop(0).ljust(width)
        return ' '*width

    generated = re.sub(r'[^\r\n]+',fill,source[start:end])
    if remaining:
        raise ValueError(f'FIX001: {FIX} does not fit the pinned diagnostic block')
    return start,end,generated


def plan(inputs, texts, edits, applied):
    selected = {}
    for path,text in zip(inputs,texts):
        if path.name in MODULES:
            raw = path.read_bytes()
            if path.name in selected or digest(raw) != MODULES[path.name] or raw.decode('cp1251') != text:
                raise ValueError(f'FIX001: {FIX} requires the exact archived {path.name}')
            selected[path.name] = (path,text)
    if selected.keys() != MODULES.keys():
        raise ValueError(f'FIX001: {FIX} requires the pinned GOZWindow, uMainConst and uLibProc modules')
    path,source = selected['GOZWindow.mpas']
    edits.setdefault(path,[]).append(source_edit(source))
    applied.append({'id':FIX,'version':1,'stage':'before-preprocess','source':str(path),
                    'sha256':SOURCE_SHA,'behavior':'Replay measured ordered Real32 stores and final FPSCR'})


def verify_build(root, *, applied, libraries, target, fpu, flags, project, rtl_fingerprint):
    fixes = {row['id'] for row in applied}
    if (FIX in fixes) != (LIBRARY in libraries):
        raise ValueError(f'FIX001: select {FIX} and {LIBRARY} together')
    if FIX not in fixes:
        return
    if (target,fpu,flags,rtl_fingerprint) != (TARGET,FPU,FLAGS,RTL_FINGERPRINT):
        raise ValueError(f'FIX001: {FIX} requires the pinned W7 hardware-FPU and RTL build')
    if (project is None or Path(project['path']).name.casefold() != 'gozwindow.mppar' or
            len(project['sources']) != 25 or project['excludedUnits'] or project['additionalSources'] or
            'goz-window-atan2' not in fixes or 'pow-goz-f767' not in libraries):
        raise ValueError(f'FIX001: {FIX} requires the full GOZ-Window W7 project and its measured math libraries')
    if any(digest((root/path).read_bytes())!=expected for path,expected in RUNTIME.items()):
        raise ValueError(f'FIX001: {FIX} requires the pinned math runtime sources')
