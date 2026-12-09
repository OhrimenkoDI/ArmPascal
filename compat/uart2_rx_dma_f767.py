"""Bind verified circular USART2 receive buffers to validated F767 memory ranges."""

from .callback_project import Module
from .capacities import CapacityConstants
from .chararrays import char_arrays
from .ram_scopes import ScalarScopes


LIBRARY = 'uart2-rx-dma-f767'
TARGET = 'STM32F767ZI'
WINDOW_START, WINDOW_END = 0x2000EC82, 0x2000ED04
BYTES, TRANSFERS = WINDOW_END-WINDOW_START, 128
SHUTTLE_WINDOW_START, SHUTTLE_BYTES, SHUTTLE_TRANSFERS = 0x2000EBC8, 252, 250
G2T_WINDOW_START = 0x2000D5BF
LINKED_LAYOUT = 'aero15t'
LAYOUT_DEFINES = {'goz-shuttle':'APCGoZShuttleUART2RxDMALayout',
                  'goz-g2t':'APCGoZG2TUART2RxDMALayout',
                  LINKED_LAYOUT:'APCF767UART2RxLinkedSRAM'}
ADDRESS, REMAINING = 'dma1_s5m0ar', 'dma1_s5ndtr'
HELPERS = {'apcf767programuart2rx','apcf767startuart2rx','apcf767readuart2rxcount'}
OWNED = {ADDRESS,REMAINING} | HELPERS
END = {';','end','else'}


def buffer_layout(dtcm_layout):
    if dtcm_layout is None:
        return WINDOW_START, BYTES, TRANSFERS
    if dtcm_layout == 'goz-shuttle':
        return SHUTTLE_WINDOW_START, SHUTTLE_BYTES, SHUTTLE_TRANSFERS
    if dtcm_layout == 'goz-g2t':
        return G2T_WINDOW_START, BYTES, TRANSFERS
    raise ValueError(f'MP044: No UART2 RX configuration for {dtcm_layout}')


def lower_uart2_rx_dma(tokens, path, libraries, *, dtcm_layout=None):
    if LIBRARY not in libraries:
        return [],set(),False

    from .frontend import CompatibilityError

    keys = [token.text.lower() for token in tokens]
    used = [i for i,key in enumerate(keys) if key in OWNED]
    if not used:
        return [],set(),False

    def fail(i, reason):
        raise CompatibilityError(path,tokens[i],'MP044',reason)

    for i in used:
        if keys[i] in HELPERS or (i and keys[i-1] in ('.','@','^')):
            fail(i,'Use the original bare DMA1 Stream 5 register syntax')

    linked_buffer = dtcm_layout == LINKED_LAYOUT
    prefix = 'usart2' if linked_buffer else 'uart2'
    buffer_name = prefix + 'resivebuf'
    starts = [i for i in used if keys[i] == ADDRESS]
    counters = [i for i in used if keys[i] == REMAINING and keys[i+1:i+2]==[':=']]
    if len(starts)!=1 or len(counters)!=1:
        fail(used[0],'USART2 RX requires one adjacent M0AR and NDTR binding')
    start = starts[0]
    if (start==0 or keys[start-1] not in (';','begin') or counters[0]!=start+8
            or keys[start+1:start+10]!=[':=','@',buffer_name,'[','0',']',';',REMAINING,':=']):
        fail(start,'Expected adjacent RX buffer element address and DMA1_S5NDTR assignments')

    module = Module(tokens,path)
    scopes = ScalarScopes(module,{'byte':'byte'},fail)
    routine = scopes.owners[start]
    body = scopes.bodies.get(routine)
    if not body or keys[routine]!='usart2dmainit' or module.name!='uusart2dma':
        fail(start,'UART2 RX binding requires uUSART2DMA.USART2DMAinit')

    bindings = scopes.names.get(buffer_name,())
    if len(bindings)!=1 or bindings[0].storage!='module' or bindings[0].declaration>=start:
        fail(start+3,'UART2 RX requires one directly declared module-level Char buffer')
    declaration = bindings[0].declaration
    descriptor = char_arrays(tokens).get(declaration+2)
    if not descriptor or keys[declaration+1]!=':':
        fail(start+3,'UART2 RX requires a direct Char array type')
    address, byte_size, transfers = (None, BYTES, TRANSFERS) if linked_buffer else buffer_layout(dtcm_layout)
    capacity, type_end, lower = descriptor
    if capacity!=byte_size-1 or lower!=0 or keys[type_end+1:type_end+2]!=[';']:
        fail(start+3,f'UART2 RX requires a zero-based {byte_size}-byte Char buffer')

    if linked_buffer and keys[type_end+2:type_end+3] in (
        ['absolute'], ['section'], ['external'], ['volatile'], ['sfr'],
    ):
        fail(start+3,'UART2 RX requires unqualified linker-managed storage')

    constants = CapacityConstants(tokens)
    try:
        count = constants.expression(start+10,start+11)
    except ValueError as exc:
        fail(start+10,f'Expected a statically resolved UART2 RX transfer count: {exc}')
    if count!=transfers or keys[start+11:start+12]!=[';']:
        fail(start+10,f'UART2 RX requires exactly {transfers} byte transfers')

    indices = (prefix + 'strbuf', prefix + 'endbuf')
    tail = [indices[0],':=','0',';',indices[1],':=','0',';','dma1_s5cr','.','en',':=','1']
    arm = start+12
    tail_end = arm+len(tail)
    if (not body[0]<start<tail_end<=body[1] or keys[arm:tail_end]!=tail
            or not END.intersection(keys[tail_end:tail_end+1])):
        fail(start,'Expected both byte-index resets immediately before starting Stream 5')
    for name in indices:
        items = scopes.names.get(name,())
        if len(items)!=1 or items[0].storage!='module' or items[0].kind!='byte':
            fail(start,'UART2 RX index resets require directly declared module-level bytes')

    buffer = tokens[start+3].text
    args = f'@{buffer}[0], System.SizeOf({buffer}), {count}'
    edits = [(tokens[start].start,tokens[start+6].end,f'APCF767ProgramUART2Rx({args})'),
             (tokens[arm+8].start,tokens[arm+12].end,f'APCF767StartUART2Rx({args})')]
    if address is not None:
        edits.append((tokens[type_end].end,tokens[type_end].end,f' absolute ${address:08X}'))
    edits.extend((tokens[i].start,tokens[i].end,'') for i in range(start+8,start+12))
    for i in used:
        if keys[i]==REMAINING and i!=counters[0]:
            edits.append((tokens[i].start,tokens[i].end,'APCF767ReadUART2RxCount'))
    return edits,{tokens[start+3].start},address is not None
