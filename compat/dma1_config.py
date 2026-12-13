"""Translate the F401 DMA1 stream configuration used by TIM3."""

LIBRARY = 'dma1-config-f401'
STREAMS = (2, 4, 5, 7)
DMA1_STREAM0 = 0x40026010
STREAM_REGISTER_BYTES = 0x18
CONTROL = {f'dma1_s{stream}cr': stream for stream in STREAMS}
FIFO = {f'dma1_s{stream}fcr': stream for stream in STREAMS}
PERIPHERAL = {f'dma1_s{stream}par': stream for stream in STREAMS}
FIELD_OFFSETS = {'en': 0, 'htie': 3, 'dir0': 6, 'dir1': 7, 'circ': 8, 'minc': 10,
                 'psize0': 11, 'psize1': 12, 'msize0': 13, 'msize1': 14,
                 'chsel0': 25, 'chsel1': 26, 'chsel2': 27}
BITS = {f'{name}_{register}_bit': (stream, bit) for register, stream in CONTROL.items()
        for name, bit in FIELD_OFFSETS.items()}
CLOCK = 'dma1en_bit'
HELPERS = {'apcenabledma1clock', 'apczerodma1stream', 'apcstopdma1stream',
           'apcstopdma1streamat', 'apcdma1streams', 'tdma1streamregisters',
           'apcdma1bitaliases', 'apcdma1aliasstride',
           'apcwritedma1configbit', 'apcwritedma1configbits', 'apcwritedma1configwords',
           'apcdma1setdirectmode',
           'apcdma1bindtimer3peripheral', 'apcreaddma1streamenable'}
OWNED = {CLOCK} | set(CONTROL) | set(FIFO) | set(PERIPHERAL) | set(BITS) | HELPERS
END = {';', 'end', 'else', 'until'}


def config_run(keys, start):
    """Pack adjacent standalone bit writes, in execution order, for one stream."""
    if start == 0 or keys[start-1] not in {'begin', ';'}:
        return None
    stream, _ = BITS[keys[start]]
    position, steps = start, 0
    for index in range(10):
        statement = keys[position:position+4]
        if len(statement) != 4:
            break
        name, operator, value, end = statement
        binding = BITS.get(name)
        if binding is None or binding[0] != stream or binding[1] == 0:
            break
        if operator != ':=' or value not in {'0', '1'} or end != ';':
            break
        steps |= (binding[1] | (int(value) << 5)) << (6*index)
        position += 4
    return (position, steps) if position-start >= 12 else None


# RM0368 table 28: I2C1 RX streams 0/5 and TX streams 6/7 on channel 1.
# An address binding neither configures the channel nor enables a transfer.
I2C1_PAR = {f'dma1_s{stream}par': stream for stream in (0, 5, 6, 7)}
I2C1_DR = 0x40005410


def lower_i2c1_par(tokens, keys, path, tx):
    from .frontend import CompatibilityError

    edits, covered = [], set()
    for i, name in enumerate(keys):
        if name == 'i2c1_dr' and i not in covered:
            raise CompatibilityError(path, tokens[i], 'MP036',
                                     'I2C1_DR is address-only in a direct DMA1 PAR assignment')
        if name not in I2C1_PAR:
            continue
        direct = keys[i+1:i+4] == [':=', '@', 'i2c1_dr']
        if not direct and name in PERIPHERAL:
            continue  # Keep the existing TIM3 checks.
        if (not direct or not i or keys[i-1] not in {';', 'begin', 'then', 'else', 'do', 'repeat', ':'}
                or not END.intersection(keys[i+4:i+5])):
            raise CompatibilityError(path, tokens[i], 'MP036',
                                     'Expected a direct DMA1 PAR assignment of @I2C1_DR')
        # Mirror DisabledStream in MikroDMA1ConfigF401 without claiming a transfer.
        # A compound statement also preserves a surrounding IF ... THEN ... ELSE.
        stream = I2C1_PAR[name]
        base = f'MikroDMA1ConfigF401.APCDMA1Streams[{stream}]'
        code = (f'begin if (MikroCompat.__APCVolatileLoad32(@{base}.CR) and 1) <> 0 then System.Halt(215); '
                f'MikroCompat.__APCVolatileStore32(@{base}.PAR, ${I2C1_DR:08X}) end')
        edits.append((tokens[i].start, tokens[i].end, tx.get(i, code)))
        edits.extend((t.start, t.end, '') for t in tokens[i+1:i+4])
        covered.update((i, i+3))
    return edits, covered


def lower_dma1_config(tokens, path, libraries, tx):
    if LIBRARY not in libraries:
        return []
    from .frontend import CompatibilityError
    from .tim3_registers import LIBRARY as TIMER_LIBRARY, PAR

    keys = [token.text.lower() for token in tokens]
    registers = {par: compare for compare, par in PAR.items()}
    edits, covered = lower_i2c1_par(tokens, keys, path, tx) if 'i2c1-f401' in libraries else ([], set())
    batch_end = 0
    for i, name in enumerate(keys):
        if i < batch_end or i in covered or name not in OWNED:
            continue

        def fail(reason):
            raise CompatibilityError(path, tokens[i], 'MP036', reason)

        if name in HELPERS or (i and keys[i-1] in {'.', '^', '@'}):
            fail('Expected a direct DMA1 configuration assignment')
        operator = i+1
        stream_enable = BITS[name][0] if name in BITS and BITS[name][1] == 0 else None
        if name in CONTROL and keys[i+1:i+3] == ['.', 'en']:
            operator += 2
            stream_enable = CONTROL[name]
        if stream_enable is not None and keys[operator:operator+1] != [':=']:
            if keys[max(0, i-2):i] != ['while', '('] or keys[operator:operator+4] != ['=', '1', ')', 'do']:
                fail('DMA1 stream EN reads support WHILE (EN = 1) DO')
            edits.append((tokens[i].start, tokens[i].end, f'APCReadDMA1StreamEnable({stream_enable})'))
            edits.extend((token.start, token.end, '') for token in tokens[i+1:operator])
            continue
        if keys[operator:operator+1] != [':=']:
            fail('Expected a direct DMA1 configuration assignment')
        if name in PERIPHERAL:
            if keys[i+2:i+4] == ['@', 'i2c1_dr']:
                fail('I2C1 DR address requires i2c1-f401 and DMA1 stream 0, 5, 6 or 7')
            if (TIMER_LIBRARY not in libraries or keys[i+2:i+4] != ['@', registers[name]]
                    or not END.intersection(keys[i+4:i+5])):
                fail('DMA1 PAR requires the matching TIM3 CCR address and the TIM3 register library')
            edits.extend([(tokens[i].start, tokens[i].end, f'APCDMA1BindTimer3Peripheral({PERIPHERAL[name]},'),
                          (tokens[i+1].start, tokens[i+1].end, ''), (tokens[i+3].end, tokens[i+3].end, ')')])
            continue

        if keys[operator+1:operator+2] not in (['0'], ['1']) or not END.intersection(keys[operator+2:operator+3]):
            fail('DMA1 configuration assignment requires the literal 0 or 1')
        value = int(keys[operator+1])
        if name == CLOCK:
            if value != 1:
                fail('Disabling a DMA1 clock requires a controller ownership policy')
            replacement = 'APCEnableDMA1Clock()'
        elif stream_enable is not None:
            if value == 1:
                if tx and stream_enable == 7:
                    raise CompatibilityError(path, tokens[i], 'MP038',
                                             'I2C1 DMA1 stream 7 start requires exclusive ownership and a verified transfer policy')
                # Keep the unresolved alias until the transfer validation can own it.
                continue
            address = DMA1_STREAM0 + STREAM_REGISTER_BYTES * stream_enable
            replacement = f'APCStopDMA1StreamAt(${address:08X})'
        elif name in CONTROL or name in FIFO:
            if value != 0:
                fail('Whole DMA1 configuration writes are supported only with zero')
            replacement = (f'APCZeroDMA1Stream({CONTROL[name]})' if name in CONTROL else
                           f'APCDMA1SetDirectMode({FIFO[name]})')
        else:
            stream, bit = BITS[name]
            run = config_run(keys, i)
            if run is not None:
                batch_end, steps = run
                low, high = steps & 0xFFFFFFFF, steps >> 32
                code = f'APCWriteDMA1ConfigWords({stream}, ${low:X}, ${high:X})'
                edits.append((tokens[i].start, tokens[i].end, code))
                edits.extend((token.start, token.end, '') for token in tokens[i+1:batch_end-1])
                continue
            step = bit | (value << 5)
            replacement = f'APCWriteDMA1ConfigWords({stream}, ${step:X}, 0)'
        edits.append((tokens[i].start, tokens[i].end, replacement))
        edits.extend((token.start, token.end, '') for token in tokens[i+1:operator+2])
    return edits
