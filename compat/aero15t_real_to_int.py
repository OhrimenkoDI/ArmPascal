"""Retain the measured F32 to LongInt assignments in the archived unit."""

from .eth_mmio_f767 import pin_sources
from .goz_window_strtofloat import TARGET


FIX = 'aero15t-real-to-int'
UNIT = 'APCRealAdjustF767'
SOURCE = 'utranslate'
SHA = '76654fe443409fbe45d5d0aa143775efe23d8984d4cb8cd3487da0901e250c62'


def fail(message):
    raise ValueError(f'FIX001: {FIX} {message}')


def adjustment(delta, divisor, base, subtract):
    return f'{UNIT}.LegacyF32Adjustment({delta}, System.Single({divisor}), {base}, {subtract})'


def plan(inputs, texts, edits, applied):
    from .frontend import tokenize

    modules = pin_sources(inputs, texts, {SOURCE:SHA}, fail)
    path, source = next((path, text) for path,text in zip(inputs,texts) if str(path) == modules[SOURCE])
    tokens = [token for token in tokenize(source) if token.kind not in ('comment','space')]
    keys = [token.text.casefold() for token in tokens]
    if keys[:4] != ['unit', SOURCE, ';', 'uses']:
        fail('requires the verified unit import list')
    change = [(tokens[4].start, tokens[4].start, UNIT+', ')]
    for axis, operator, divisor, subtract in (('t','-','cmmPerPulse','True'), ('p','+','cDegPerPuls','False')):
        for index in range(1,5):
            field = f'SSI_RAW_{axis}'
            base = f'MainVar.ArBlockDATA[{index}].{field}'
            destination = f'mainvar . eeprommem . blockdata [ {index} ] . {field}'
            operand = f'mainvar . arblockdata [ {index} ] . {field}'
            pattern = f'{destination} := {operand} {operator} vdistr / {divisor} ;'.lower().split()
            matches = [i for i in range(len(keys)) if keys[i:i+len(pattern)] == pattern]
            if len(matches) != 1:
                fail('requires one original update for '+base)
            start, = matches
            rhs = start + pattern.index(':=') + 1
            last = start + len(pattern) - 2
            change.append((tokens[rhs].start,tokens[last].end,adjustment('vdistR',divisor,base,subtract)))
    edits.setdefault(path,[]).extend(change)
    applied.append({'id':FIX,'stage':'frontend','version':1,'source':str(path),'sha256':SHA,
                    'behavior':'Retain ordered binary32 arithmetic and FPSCR rounding to LongInt'})


def verify_target(applied, target, fpu):
    if any(row['id'] == FIX for row in applied) and (target != TARGET or fpu != 'VFPV3_D16'):
        fail(f'requires {TARGET} with its hardware FPU')
