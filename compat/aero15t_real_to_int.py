"""Retain the measured F32 to LongInt assignments in archived units."""

from .eth_mmio_f767 import pin_sources
from .goz_window_strtofloat import TARGET, UNIT as REAL_UNIT


FIX = 'aero15t-real-to-int'
UNIT = 'APCRealAdjustF767'
SOURCE = 'utranslate'
SHA = '76654fe443409fbe45d5d0aa143775efe23d8984d4cb8cd3487da0901e250c62'
MODEL = 'umastermodel'
MODEL_SHA = '7d87df47d7a91714996be4055b585fea9978c1e1b7c984e756af268dd495e41d'
SERVICE = 'uservicemove'
SERVICE_SHA = '3c1c21f086093368e271aab5f4f136bb9c42d4e5265b89fd7e9620d7a3550f6c'
DRIVER = 'udrivedcpc'
DRIVER_SHA = '2d3e50d03c3299a06d02b4c5b97e04ace676ac976dbe5ccf1c679af0b198a4a2'
RADIO = 'uradiomove'
RADIO_SHA = '2d4d1c323b935179b4834ddfe126bccef6cd5cfcc3d5ee4eb4091fb09f85896e'
SERVICE_SPEEDS = {1000:1666666, 500:833333}
MAIN = 'umaincycle'
MAIN_SHA = 'ec7e9f5dbe2c0c61cc7ed3fae3d89f604c27cdcc30d79a87a3a116e3fef50969'
MAIN_OFFSETS = {'t':'4166.66650390625','p':'4053.33349609375'}


def fail(message):
    raise ValueError(f'FIX001: {FIX} {message}')


def adjustment(delta, divisor, base, subtract):
    return f'{UNIT}.LegacyF32Adjustment({delta}, System.Single({divisor}), {base}, {subtract})'


def rounded_value(value):
    return f'{REAL_UNIT}.LegacyF32ToInt32({value})'


def edit_model(tokens):
    keys = [token.text.casefold() for token in tokens]
    pattern = ('mainvar . srl2pack . liftservicetarget := '
               'mainvar . srl1pack . liftservicetarget ;').split()
    matches = [i for i in range(len(keys)) if keys[i:i+len(pattern)] == pattern]
    if keys[:4] != ['unit', MODEL, ';', 'uses'] or len(matches) != 1:
        fail('requires the original LiftServiceTarget assignment')
    start, = matches
    first, last = start + pattern.index(':=') + 1, start + len(pattern) - 2
    return [(tokens[4].start, tokens[4].start, REAL_UNIT+', '),
            (tokens[first].start,tokens[last].end,rounded_value('MainVar.SRL1Pack.LiftServiceTarget'))]


def edit_service(tokens):
    keys = [token.text.casefold() for token in tokens]
    change = []
    for scale, count in ((1000,1),(500,4)):
        pattern = f'mainvar . ardriveword [ 9 ] . target_velocity := {scale} * crpm ;'.split()
        matches = [i for i in range(len(keys)) if keys[i:i+len(pattern)] == pattern]
        if len(matches) != count:
            fail('requires the original folded service speeds')
        for start in matches:
            first, last = start + pattern.index(':=') + 1, start + len(pattern) - 2
            change.append((tokens[first].start,tokens[last].end,str(SERVICE_SPEEDS[scale])))
    return change


def radio_speed(magnitude, rpm):
    return rounded_value(f'System.Single(2000.0) * {magnitude} * System.Single({rpm})')


def radio_word(value):
    return f'System.Word({REAL_UNIT}.LegacyF32ToUInt32({value}))'


def edit_radio(tokens):
    keys = [token.text.casefold() for token in tokens]
    if keys[:4] != ['unit', RADIO, ';', 'uses']:
        fail('requires the original uRadioMove import list')
    change = [(tokens[4].start, tokens[4].start, REAL_UNIT+', ')]
    speed = ('mainvar . ardriveword [ 9 ] . target_velocity := '
             '2000.0 * absr ( kspeedwithlimet ) * crpm ;')
    patterns = [(speed, radio_speed('AbsR(kSpeedWithLimet)', 'cRPM'))]
    patterns.extend((f'mainvar . gidro_ccr{index} := p{index}r ;', radio_word(f'P{index}r'))
                    for index in range(1,5))
    for expression, replacement in patterns:
        pattern = expression.split()
        matches = [i for i in range(len(keys)) if keys[i:i+len(pattern)] == pattern]
        if len(matches) != 1:
            fail('requires each original uRadioMove assignment')
        start, = matches
        first, last = start + pattern.index(':=') + 1, start + len(pattern) - 2
        change.append((tokens[first].start,tokens[last].end,replacement))
    return change


def status_mask(value):
    return f'(System.LongWord(0) - System.LongWord(System.Ord(({value} and $0000FFFF) = 0)))'


def main_offset(value, axis):
    return rounded_value(f'System.Single({value}) - System.Single({MAIN_OFFSETS[axis]})')


def main_graph_speed(value):
    return f'System.SmallInt({rounded_value(f"{value} * System.Single(10000)")})'


def edit_main(tokens):
    keys = [token.text.casefold() for token in tokens]
    if keys[:4] != ['unit', MAIN, ';', 'uses']:
        fail('requires the original uMainCycle import list')
    change = [(tokens[4].start, tokens[4].start, REAL_UNIT+', ')]

    def replace(pattern,first,last,result):
        matches = [i for i in range(len(keys)) if keys[i:i+len(pattern)] == pattern]
        if len(matches) != 1:
            fail('requires one original main cycle expression')
        start, = matches
        change.append((tokens[start+first].start,tokens[start+last].end,result))

    masked = '( mainvar . srl4pack . safstatus2 and 0x0000ffff = 0 )'
    replacement = status_mask('MainVar.SRL4Pack.SafStatus2')
    patterns = ((f'if {masked} <> lastsafstatus2 then',1),
                (f'lastsafstatus2 := {masked} ;',2))
    for expression,first in patterns:
        replace(expression.split(),first,first+len(masked.split())-1,replacement)
    telemetry = 'pgadddata ( 5 , maxspeed * 10000 ) ;'.split()
    replace(telemetry,4,6,main_graph_speed('MaxSpeed'))

    for axis, numerator, divisor in (('t','100.0','cmmperpulse'),('p','90.0','cdegperpuls')):
        for index in range(1,5):
            value = f'MainVar.ArBlockDATA[{index}].SSI_RAW_{axis}'
            pattern = f'lg := mainvar . arblockdata [ {index} ] . ssi_raw_{axis} - {numerator} / {divisor} ;'.split()
            replace(pattern,2,len(pattern)-2,main_offset(value,axis))
    return change


def plan(inputs, texts, edits, applied):
    from .frontend import tokenize

    sources = {SOURCE:SHA, MODEL:MODEL_SHA, SERVICE:SERVICE_SHA, DRIVER:DRIVER_SHA, RADIO:RADIO_SHA, MAIN:MAIN_SHA}
    modules = pin_sources(inputs, texts, sources, fail)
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
    for module, transform in ((MODEL,edit_model),(SERVICE,edit_service),(RADIO,edit_radio),(MAIN,edit_main)):
        owner, text = next((owner,text) for owner,text in zip(inputs,texts) if str(owner) == modules[module])
        module_tokens = [token for token in tokenize(text) if token.kind not in ('comment','space')]
        edits.setdefault(owner,[]).extend(transform(module_tokens))
    applied.append({'id':FIX,'stage':'frontend','version':5,'source':str(path),'sha256':SHA,
                    'requirements':{modules[name]:digest for name,digest in sources.items() if name!=SOURCE},
                    'behavior':'Retain ordered binary32 arithmetic and FPSCR rounding to integer storage'})


def verify_target(applied, target, fpu):
    if any(row['id'] == FIX for row in applied) and (target != TARGET or fpu != 'VFPV3_D16'):
        fail(f'requires {TARGET} with its hardware FPU')
