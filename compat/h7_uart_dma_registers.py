"""STM32H743/H723 USART, DMA1/2 and DMAMUX1 register aliases."""

LIBRARY = 'uart-dma-registers-h7'
UNIT = 'MikroUartDmaRegistersH7'
TARGETS = ('STM32H743VI', 'STM32H723ZG')

UARTS = {
    'usart1': 0x40011000, 'usart2': 0x40004400, 'usart3': 0x40004800,
    'usart6': 0x40011400, 'uart4': 0x40004C00, 'uart7': 0x40007800,
}
UART_OFFSETS = {
    'cr1': 0, 'cr2': 4, 'cr3': 8, 'brr': 0xC, 'gtpr': 0x10,
    'rtor': 0x14, 'rqr': 0x18, 'isr': 0x1C, 'icr': 0x20,
    'rdr': 0x24, 'tdr': 0x28, 'presc': 0x2C,
}
DMA = {'dma1': 0x40020000, 'dma2': 0x40020400}
DMA_STATUS = {'lisr': 0, 'hisr': 4, 'lifcr': 8, 'hifcr': 0xC}
DMA_FIELDS = {'cr': 0, 'ndtr': 4, 'par': 8, 'm0ar': 0xC, 'm1ar': 0x10, 'fcr': 0x14}
BDMA_FIELDS = {'ccr':0,'cndtr':4,'cpar':8,'cmar':12}
BDMA_BITS = {'en':0,'tcie':1,'htie':2,'teie':3,'dir':4,'circ':5,'pinc':6,'minc':7,
             'psize0':8,'psize1':9,'msize0':10,'msize1':11,'pl0':12,'pl1':13,'mem2mem':14}
REGISTERS = (
    {f'{uart}_{name}': base+offset for uart,base in UARTS.items() for name,offset in UART_OFFSETS.items()}
    | {f'{dma}_{name}': base+offset for dma,base in DMA.items() for name,offset in DMA_STATUS.items()}
    | {f'{dma}_s{stream}{name}': base+0x10+0x18*stream+offset
       for dma,base in DMA.items() for stream in range(8) for name,offset in DMA_FIELDS.items()}
    | {f'dmamux1_c{channel}cr': 0x40020800+4*channel for channel in range(16)}
    | {'bdma_isr':0x58025400,'bdma_ifcr':0x58025404}
    | {f'bdma_{name}{channel+1}':0x58025408+0x14*channel+offset
       for channel in range(8) for name,offset in BDMA_FIELDS.items()}
    | {f'dmamux2_c{channel}cr':0x58025800+4*channel for channel in range(8)}
)

# Each group identifies readable fields, ordinary RW fields, or action writes.
UART_BITS = {
    'cr1': ('rw', {'ue':0, 're':2, 'te':3, 'idleie':4, 'rxneie':5, 'tcie':6, 'txeie':7}),
    'cr2': ('rw', {'clken':11, 'stop0':12, 'stop1':13, 'rxinv':16, 'txinv':17}),
    'cr3': ('rw', {'eie':0, 'hdsel':3, 'dmar':6, 'dmat':7, 'ddre':13}),
    'isr': ('read', {'ore':3, 'idle':4, 'rxne':5, 'tc':6, 'txe':7, 'busy':16}),
    'icr': ('action', {'orecf':3, 'idlecf':4, 'tccf':6}),
    'rqr': ('action', {'rxfrq':3, 'txfrq':4}),
}
DMA_BITS = {
    'cr': {'en':0, 'dmeie':1, 'teie':2, 'htie':3, 'tcie':4, 'pfctrl':5, 'dir0':6, 'dir1':7,
           'circ':8, 'pinc':9, 'minc':10, 'psize0':11, 'psize1':12, 'msize0':13, 'msize1':14,
           'pl0':16, 'pl1':17, 'dbm':18, 'ct':19, 'pburst0':21, 'pburst1':22, 'mburst0':23, 'mburst1':24},
    'fcr': {'fth0':0, 'fth1':1, 'dmdis':2, 'feie':7},
}
ALIASES = (
    {f'{name}_{uart}_{reg}_bit': (f'{uart}_{reg}', bit, policy)
     for uart in UARTS for reg,(policy,fields) in UART_BITS.items() for name,bit in fields.items()}
    | {f'{name}_{dma}_s{stream}{reg}_bit': (f'{dma}_s{stream}{reg}', bit, 'rw')
       for dma in DMA for stream in range(8) for reg,fields in DMA_BITS.items() for name,bit in fields.items()}
    | {f'tcif{stream}_{dma}_{reg}_bit': (f'{dma}_{reg}', bit, 'read')
       for dma in DMA for reg,first in (('lisr',0),('hisr',4))
       for stream,bit in enumerate((5,11,21,27), first)}
    | {f'{name}_bdma_ccr{channel}_bit':(f'bdma_ccr{channel}',bit,'rw')
       for channel in range(1,9) for name,bit in BDMA_BITS.items()}
    | {'bdmaen_bit':('rcc_ahb4enr',21,'rw'), 'i2c4en_bit':('rcc_apb4enr',7,'rw'), 'gpioaen_bit': ('rcc_ahb4enr', 0, 'rw'), 'gpiocen_bit': ('rcc_ahb4enr', 2, 'rw'),
       'gpioeen_bit': ('rcc_ahb4enr', 4, 'rw'),
       'usart6en_bit': ('rcc_apb2enr', 5, 'rw'), 'usart6en_rcc_apb2enr_bit': ('rcc_apb2enr', 5, 'rw'),
       'sram1en_rcc_ahb2enr_bit': ('rcc_ahb2enr', 29, 'rw')}
)
OWNED = frozenset(REGISTERS) | frozenset(ALIASES)
PAR_REGISTERS = ({f'{dma}_s{stream}par' for dma in DMA for stream in range(8)}
                 | {f'bdma_cpar{channel}' for channel in range(1,9)})
UART_DATA_REGISTERS = {f'{uart}_{name}' for uart in UARTS for name in ('rdr','tdr')}


def render(unit=UNIT, registers=REGISTERS):
    lines = [
        f'unit {unit};', '{$mode objfpc}{$H-}',
        '{$if not (defined(FPC_MCU_STM32H743VI) or defined(FPC_MCU_STM32H723ZG))}',
        '  {$fatal This unit requires a verified STM32H7 target}', '{$endif}',
        'interface', 'var',
    ]
    lines.extend(f'  {name.upper()}: System.LongWord absolute ${addr:08X};'
                 for name,addr in registers.items())
    lines.extend(('implementation','end.',''))
    return '\r\n'.join(lines).encode('ascii')


def matches_explicit_alias(keys, index, aliases=ALIASES, registers=REGISTERS):
    alias = aliases.get(keys[index])
    if alias is None:
        return False
    register, bit, _ = alias
    return (register in registers and keys[index+1:index+5] == [':','sbit','at',register]
            and keys[index+5:index+8] in (['.',f'b{bit}',';'], ['.',str(bit),';']))


def lower_accesses(tokens, path, *, explicit_edits=(), uart=True, i2c=False):
    from .frontend import CompatibilityError

    keys = [token.text.casefold() for token in tokens]
    edits = []
    data_registers = UART_DATA_REGISTERS if uart else set()
    aliases = {name:(UNIT if register in REGISTERS else 'MikroClockRegistersH7',register,bit,policy)
               for name,(register,bit,policy) in ALIASES.items()} if uart else {}
    dotted_uart_bits = {
        (f'{peripheral}_{register}', field): aliases[f'{field}_{peripheral}_{register}_bit']
        for peripheral in UARTS
        for register, (_, fields) in UART_BITS.items()
        for field in fields
    } if uart else {}
    if i2c:
        from . import h7_i2c_registers as i2c_profile
        if uart:
            data_registers = data_registers | i2c_profile.DATA_REGISTERS
        aliases.update((name,(i2c_profile.UNIT,*binding)) for name,binding in i2c_profile.ALIASES.items())
    explicit_ranges = [(start, stop) for start, stop, _ in explicit_edits if start < stop]
    for i, key in enumerate(keys):
        if (key in PAR_REGISTERS and i>0 and i+4<len(keys)
                and keys[i-1] in (';','begin','then','else','do','repeat',':')
                and keys[i+1:i+3]==[':=','@'] and keys[i+3] in data_registers
                and keys[i+4] in (';','end','else')):
            edits.extend(((tokens[i+2].start,tokens[i+2].start,'System.PtrUInt('),
                          (tokens[i+3].end,tokens[i+3].end,')')))
        previous = keys[i-1] if i else ''
        reference = aliases.get(key)
        field_end = i
        if reference is None and previous != '.' and i+2 < len(keys) and keys[i+1] == '.':
            reference = dotted_uart_bits.get((key, keys[i+2]))
            field_end = i+2
        if reference is None or any(start <= tokens[i].start < stop for start, stop in explicit_ranges):
            continue
        owner, register, bit, policy = reference
        word = f'{owner}.{register.upper()}'
        mask = f'${1<<bit:X}'
        token = tokens[i]
        following = keys[field_end+1:field_end+4]
        if following[:1]==[':=']:
            if (previous not in (';','begin','then','else','do','repeat',':') or len(following)!=3
                    or following[1] not in ('0','1') or following[2] not in (';','end','else')):
                raise CompatibilityError(path,token,'MP024','H7 peripheral bit writes require a direct literal assignment')
            if policy=='read' or (policy=='action' and following[1]!='1'):
                raise CompatibilityError(path,token,'MP024','H7 peripheral bit write violates its register access policy')
            value = (mask if policy=='action' else f'{word} or {mask}' if following[1]=='1'
                     else f'{word} and not System.LongWord({mask})')
            edits.append((token.start,tokens[field_end+2].end,f'{word} := {value}'))
        elif (previous in ('(', 'if','while','until','and','or') and len(following)==3
              and following[0] in ('=','<>') and following[1] in ('0','1')
              and following[2] in (')','then','do','and','or',';','end') and policy!='action'):
            value = f'MikroCompat.__APCVolatileLoad32(@{word})'
            edits.append((token.start,tokens[field_end].end,f'(({value} shr {bit}) and 1)'))
        else:
            raise CompatibilityError(path,token,'MP024','H7 peripheral bit read requires a supported comparison and readable field')
    return edits
