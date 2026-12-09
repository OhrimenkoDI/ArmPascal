"""Preserve integral Modbus scheduling and typed arithmetic in pinned F767 sources."""

from .eth_mmio_f767 import pin_sources


WINDOW = 'goz-window-modbus-counts'
AERO = 'aero15t-modbus-counts'
MODULE = 'umodbus'
PROFILES = {
    WINDOW: ('2d6ab0ccf450fbf2a2baa015b55be9022e7f6ae004699e76bd408b6fa6d8e4f0', 4, range(1, 5)),
    AERO: ('6dbca29508102da06330287b60a8908ba2021ee7e990b1d94a48328596aeb4e9', 6, range(6)),
}


def angle_division(value):
    return f'{value} / System.Single(3.54)'


def plan(fix, inputs, texts, edits, applied):
    digest, slots, indices = PROFILES[fix]

    def fail(message):
        raise ValueError(f'FIX001: {fix} {message}')

    selected = pin_sources(inputs, texts, {MODULE: digest}, fail)
    path, source = next((path, source) for path, source in zip(inputs, texts) if str(path) == selected[MODULE])
    replacements = {
        'cModBusCycleCount : word = cModBusCycle/cSyperCycle':
            'cModBusCycleCount = cModBusCycle div cSyperCycle',
        'crc16(tmpData,6)': 'crc161(@tmpData[0],6)',
        'crc16(tmpData,c)': 'crc161(@tmpData[0],c)',
    }
    replacements.update({f'cModBusCycleCount*{i}/{slots}': f'(cModBusCycleCount*{i}) div {slots}'
                         for i in indices})
    if fix == AERO:
        for axis in ('X', 'Y'):
            value = f'MainVar.Ang_RAW_{axis}'
            replacements[f'{value}/3.54'] = angle_division(value)
    for original, replacement in replacements.items():
        if source.count(original) != 1:
            fail(f'expects one {original} expression')
        first = source.index(original)
        edits.setdefault(path, []).append((first, first + len(original), replacement))
    behavior = 'Preserve Modbus timer counts and call the existing byte-pointer CRC16 on tmpData'
    if fix == AERO:
        behavior += '; retain binary32 division for the two angle channels'
    applied.append({'id': fix, 'version': 1, 'source': str(path), 'sha256': digest, 'behavior': behavior})
