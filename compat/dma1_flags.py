"""Bounded support for predefined F401 DMA1 interrupt status and W1C aliases."""

LIBRARY = 'dma1-flags-f401'
FLAG_OFFSETS = {'feif': 0, 'dmeif': 2, 'teif': 3, 'htif': 4, 'tcif': 5}
START_BITS = (0, 6, 16, 22)
STATUS, CLEAR = {}, {}
for stream in range(8):
    high = stream // 4
    register = 'h' if high else 'l'
    for flag, offset in FLAG_OFFSETS.items():
        bit = START_BITS[stream % 4] + offset
        STATUS[f'{flag}{stream}_dma1_{register}isr_bit'] = (high, bit)
        CLEAR[f'c{flag}{stream}_dma1_{register}ifcr_bit'] = (high, bit)
RUNTIME = 'MikroDMA1FlagsF401'
HELPERS = {'apcdma1testflag', 'apcdma1clearflag', 'apcdma1statusregisters', 'apcdma1clearregisters'}
OWNED = set(STATUS) | set(CLEAR) | HELPERS


def lower_dma1_flags(tokens, path, libraries):
    if LIBRARY not in libraries:
        return []
    from .frontend import CompatibilityError

    keys = [token.text.lower() for token in tokens]
    edits = []
    for i, name in enumerate(keys):
        if name not in OWNED:
            continue

        def fail(reason):
            raise CompatibilityError(path, tokens[i], 'MP033', reason)

        if name in HELPERS or (i and keys[i-1] in ('.', '@', '^')):
            fail('DMA1 flag access requires a bare predefined alias')
        if name in STATUS:
            condition = keys[i-1:i] == ['if'] or keys[i-2:i] == ['if', 'not']
            if not condition or keys[i+1:i+2] != ['then']:
                fail('DMA1 status aliases support a single flag in an IF condition')
            high, bit = STATUS[name]
            expression = f'(({RUNTIME}.APCDMA1StatusRegisters[{high}] and ${1 << bit:X}) <> 0)'
            edits.append((tokens[i].start, tokens[i].end, expression))
        else:
            if (keys[i+1:i+2] != [':='] or keys[i+2:i+3] not in (['0'], ['1'])
                    or keys[i+3:i+4] not in ([';'], ['end'], ['else'], ['until'])):
                fail('DMA1 flag-clear aliases require assignment of the literal 0 or 1')
            high, bit = CLEAR[name]
            statement = (f'{RUNTIME}.APCDMA1ClearRegisters[{high}] := ${1 << bit:X}'
                         if keys[i+2] == '1' else 'begin end')
            edits.append((tokens[i].start, tokens[i+2].end, statement))
    return edits
