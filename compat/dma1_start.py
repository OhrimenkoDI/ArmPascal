"""Recognize the four TIM3 DMA1 streams as one checked start operation."""

LIBRARY = 'dma1-start-f401'
HELPER = 'apcstarttimer3dma1'
STREAM_ORDER = (4, 5, 7, 2)
CEN = 'cen_tim3_cr1_bit'
EN = tuple(f'en_dma1_s{stream}cr_bit' for stream in STREAM_ORDER)


def lower_dma1_start(tokens, path, libraries, bindings):
    if LIBRARY not in libraries:
        return [], set()
    from .frontend import CompatibilityError

    keys = [token.text.lower() for token in tokens]
    group = [part for name in EN for part in (name, ':=', '1', ';')]
    starts = set()
    edits, handled = [], set()
    buffers = {stream: (name, count) for stream, name, count in bindings}
    for i, name in enumerate(keys):
        if name == HELPER:
            raise CompatibilityError(path, tokens[i], 'MP038', 'Use the legacy four-stream start sequence directly')
        if name not in EN or keys[i+1:i+3] != [':=', '1'] or i in starts:
            continue
        if (name == 'en_dma1_s7cr_bit' and i >= 13 and
                keys[i-13:i-8] == ['dma1_s7par', ':=', '@', 'i2c1_dr', ';']):
            if 'i2c1-f401' in libraries:
                raise CompatibilityError(path, tokens[i], 'MP038',
                                         'I2C1 DMA1 stream 7 start requires exclusive ownership and a verified transfer policy')
            continue  # The PAR pass reports the missing library with MP036.
        cen = i-4
        if keys[cen:i] == ['htie_dma1_s4cr_bit', ':=', '1', ';']:
            cen -= 4
        if (i < 4 or cen < 1 or keys[cen-1] not in {';', 'begin'} or keys[cen:cen+4] != [CEN, ':=', '1', ';']
                or keys[i:i+len(group)] != group
                or set(buffers) != set(STREAM_ORDER) or len(bindings) != 4
                or len({count for _, count in buffers.values()}) != 1):
            raise CompatibilityError(path, tokens[i], 'MP038', 'Expected one complete TIM3 DMA1 start group with four statically bound Word buffers of equal transfer count')
        starts.update(range(i, i+len(group)))
        handled.add(tokens[cen].start)
        edits.extend((token.start, token.end, '') for token in tokens[cen:cen+4])
        args = ', '.join(f'@{buffers[stream][0]}[0]' for stream in STREAM_ORDER)
        call = f'APCStartTimer3DMA1({args}, {buffers[4][1]})'
        edits.append((tokens[i].start, tokens[i].end, call))
        edits.extend((token.start, token.end, '') for token in tokens[i+1:i+len(group)-1])
    return edits, handled
