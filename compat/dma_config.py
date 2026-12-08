"""Bound the F401 DMA2 stream 5/7 configuration syntax used by USART1."""

STREAMS = {f'dma2_s{stream}cr': stream for stream in (5, 7)}
CONTROL_READS = {stream: f'APCDMA2S{stream}Control' for stream in STREAMS.values()}
DIRECT_READ_NAMES = {name.lower() for name in CONTROL_READS.values()}
PERIPHERAL_ADDRESSES = {f'dma2_s{stream}par': stream for stream in (5, 7)}
BUFFER_ADDRESSES = {'dma2_s5m0ar', 'dma2_s7m0ar'}
# The zero-only bits cover the direct, 8-bit, DMA-flow-controlled policy.
ZERO_ONLY = dict(pfctrl=5, dir1=7, pinc=9, psize0=11, psize1=12, msize0=13,
                 msize1=14, pburst0=21, pburst1=22, mburst0=23, mburst1=24)
CONFIG = {**ZERO_ONLY, 'tcie': 4, 'dir0': 6, 'minc': 10, 'pl0': 16, 'pl1': 17,
          'chsel0': 25, 'chsel1': 26, 'chsel2': 27}
BITS = {f'{name}_{register}_bit': (stream, bit, int(name not in ZERO_ONLY))
        for register, stream in STREAMS.items() for name, bit in {**CONFIG, 'en': 0}.items()}
BITS.update({'circ_dma2_s5cr_bit': (5, 8, 1), **{f'dmdis_dma2_s{s}fcr_bit': (s, 2, 0) for s in (5, 7)}})
HELPERS = {'APCEnableDMA2Clock', 'APCZeroDMA2DisabledStream', 'APCReadDMA2StreamEnable',
           'APCRequestDMA2StreamDisable', 'APCWriteDMA2StreamConfigBit', 'APCSetDMA2StreamDirectMode',
           'APCBindDMA2USART1Peripheral', 'APCWriteDMA2StreamConfigBits'}
REGISTERS = set(STREAMS) | set(PERIPHERAL_ADDRESSES) | BUFFER_ADDRESSES | {'rcc_ahb1enr'}
CONFIGURATION_NAMES = REGISTERS | set(BITS) | DIRECT_READ_NAMES
OWNED = CONFIGURATION_NAMES | {'usart1_dr'} | {name.lower() for name in HELPERS}


def config_run(keys, start):
    """Pack up to eight adjacent, independently executed CR bit writes."""
    if start == 0 or keys[start-1] not in {'begin', ';'}:
        return None
    position = start
    packed = 0
    for shift in range(0, 64, 8):
        statement = keys[position:position+4]
        if len(statement) != 4:
            break
        name, operator, value, end = statement
        binding = BITS.get(name)
        if binding is None or binding[1] in (0, 2) or operator != ':=' or end != ';':
            break
        stream, bit, maximum = binding
        if value not in {'0', '1'} or int(value) > maximum:
            break
        step = bit | (int(value) << 5) | (int(stream == 7) << 6)
        packed |= step << shift
        position += 4
    if position-start < 12:
        return None
    return position, packed & 0xFFFFFFFF, packed >> 32


def lower_dma_config(tokens, path, libraries, buffer_starts=()):
    if 'dma-config-f401' not in libraries:
        return [], set()
    from .frontend import CompatibilityError

    keys = [t.text.lower() for t in tokens]
    edits = []
    address_starts = set()
    batch_end = 0
    for i, key in enumerate(keys):
        if i < batch_end or key not in CONFIGURATION_NAMES or tokens[i].start in buffer_starts:
            continue

        def fail(reason):
            raise CompatibilityError(path, tokens[i], 'MP030', reason)

        if key in DIRECT_READ_NAMES:
            fail('DMA2 stream control registers are reserved for validated polling')

        if i and keys[i-1] in {'.', '^', '@'}:
            fail('Qualified or addressed DMA configuration access is outside the supported forms')
        if key in BUFFER_ADDRESSES:
            fail('DMA memory address binding requires a validated buffer and transfer count')
        if key in PERIPHERAL_ADDRESSES:
            if keys[i+1:i+4] != [':=', '@', 'usart1_dr'] or keys[i+4:i+5] not in ([';'], ['end'], ['else'], ['until']):
                fail('DMA PAR writes only support a direct assignment of @USART1_DR')
            stream = PERIPHERAL_ADDRESSES[key]
            edits.append((tokens[i].start, tokens[i+3].end, f'APCBindDMA2USART1Peripheral({stream})'))
            address_starts.add(tokens[i+3].start)
            continue
        if key in BITS and BITS[key][1] == 0 and keys[i+1:i+2] != [':=']:
            stream = BITS[key][0]
            if keys[max(0, i-2):i] != ['while', '('] or keys[i+1:i+5] != ['=', '1', ')', 'do']:
                fail('Stream EN reads require WHILE (EN_DMA2_SxCR_bit = 1) DO')
            register = CONTROL_READS[stream]
            edits.append((tokens[i].start, tokens[i].end, f'(MikroDMAConfigF401.{register} and 1)'))
            continue

        operator = i+1
        if key == 'rcc_ahb1enr':
            if keys[i+1:i+3] != ['.', 'dma2en']:
                fail('Only the RCC_AHB1ENR.DMA2EN clock-enable field is supported')
            operator += 2
        if (keys[operator:operator+1] != [':='] or operator+2 >= len(keys)
                or keys[operator+1] not in {'0', '1'} or keys[operator+2] not in {';', 'end', 'else', 'until'}):
            fail('DMA configuration writes require a single 0 or 1 literal')
        value = int(keys[operator+1])
        if key == 'rcc_ahb1enr':
            if value != 1:
                fail('Disabling a DMA2 clock requires an ownership and idle check')
            call = 'APCEnableDMA2Clock()'
        elif key in STREAMS:
            if value != 0:
                fail('Whole stream configuration only supports zero on a disabled stream')
            call = f'APCZeroDMA2DisabledStream({STREAMS[key]})'
        else:
            stream, bit, maximum = BITS[key]
            if bit == 0:
                if value != 0:
                    fail('Starting a DMA stream requires a validated address and transfer-count policy')
                call = f'APCRequestDMA2StreamDisable({stream})'
            elif value > maximum:
                fail('Bit value is outside the supported DMA direct-mode configuration')
            elif bit == 2:
                call = f'APCSetDMA2StreamDirectMode({stream})'
            else:
                run = config_run(keys, i)
                if run is not None:
                    batch_end, first, second = run
                    call = f'APCWriteDMA2StreamConfigBits(${first:X}, ${second:X})'
                    edits.append((tokens[i].start, tokens[i].end, call))
                    edits.extend((token.start, token.end, '') for token in tokens[i+1:batch_end-1])
                    continue
                call = f'APCWriteDMA2StreamConfigBit({stream}, {bit}, {value})'
        edits.append((tokens[i].start, tokens[operator+1].end, call))
    return edits, address_starts
