"""Retain the archived integer dispatch and measured F32 conversion."""

from .eth_mmio_f767 import pin_sources
from .goz_window_strtofloat import TARGET, UNIT


FIX = 'aero15t-can-cycle'
OWNER = 'ucandrivedcpc'
SOURCES = {
    OWNER: '41cb40e654f7a2fb1fd57979e446941d283ffd60091a4c4a23dddecc1206aa3e',
    'udrivedcpc': '2d3e50d03c3299a06d02b4c5b97e04ace676ac976dbe5ccf1c679af0b198a4a2',
    'umainconst': 'ddcd2808bf3a82a6e327ecd3ccd9a34cba02488ade095765a21aab3bf13c00b9',
}
PERIOD = 'ccancyclecount : word = ccancycle / csypercycle ;'.split()
FACTOR = 17475836
SLOTS = tuple(f'ccancyclecount * {slot} / 11'+(' + 1' if slot == 0 else '')+' :' for slot in range(11))


def fail(reason):
    raise ValueError(f'FIX001: {FIX} {reason}')


def speed_conversion(value):
    return f'{UNIT}.LegacyF32ToInt32(System.Single({value}) * System.Single({FACTOR}))'


def low_word_read(value):
    return f'System.PWord(@{value})^'


def plan(inputs, texts, edits, applied):
    from .frontend import tokenize

    paths = pin_sources(inputs, texts, SOURCES, fail)
    path, source = next((path,text) for path,text in zip(inputs,texts) if str(path) == paths[OWNER])
    tokens = [token for token in tokenize(source) if token.kind not in ('comment','space')]
    keys = [token.text.casefold() for token in tokens]

    def locate(pattern):
        found = [i for i in range(len(keys)) if keys[i:i+len(pattern)] == pattern]
        if len(found) != 1:
            fail('requires a single matching CAN expression')
        return found[0]

    if keys[:4] != ['unit',OWNER,';','uses']:
        fail('requires the original unit import list')
    first = locate(PERIOD)
    cycle_entry = locate('case timercan of'.split())
    cycle_exit = locate('if timercan < ccancyclecount then'.split())
    change = [(tokens[4].start, tokens[4].start, UNIT+', '),
              (tokens[first+1].start,tokens[first+6].end,'= System.Word(cCANCycle div cSyperCycle)')]
    for slot in SLOTS:
        site = locate(slot.split())
        if not cycle_entry < site < cycle_exit:
            fail('requires each label in the original CAN dispatch')
        divide = tokens[site+3]
        change.append((divide.start,divide.end,' div '))

    for channel, index in ((1,'i * 2 - 1'), (2,'i * 2 + 0')):
        destination = f'mainvar . ardriveword [ {index} ] . target_velocity'
        value = f'MainVar.SRL4Pack.TelPackage[i].DriveData[{channel}].TARGET_VELOCITY'
        operand = f'mainvar . srl4pack . telpackage [ i ] . drivedata [ {channel} ] . target_velocity'
        pattern = f'{destination} := {operand} * cmetrpersec ;'.split()
        start = locate(pattern)
        first = start + pattern.index(':=') + 1
        last = start + len(pattern) - 2
        change.append((tokens[first].start,tokens[last].end,speed_conversion(value)))

    guard = '0x00100c4b : uzparam . parx100cs00datab2 := loword ( dwdat ) ;'.split()
    start = locate(guard)
    first = start + guard.index('loword')
    last = start + len(guard) - 2
    change.append((tokens[first].start,tokens[last].end,low_word_read('dwdat')))
    edits.setdefault(path,[]).extend(change)
    applied.append({'id':FIX,'stage':'frontend','version':1,'source':str(path),'sha256':SOURCES[OWNER],
                    'behavior':'Retain integer CAN slots, binary32 speed and a halfword load'})


def verify_target(applied, target, fpu):
    if any(row['id'] == FIX for row in applied) and (target != TARGET or fpu != 'VFPV3_D16'):
        fail(f'requires {TARGET} with its hardware FPU')
