"""Checked F767 SPI3 and EXTI setup with DMA into a linker-managed DTCM buffer."""

from .callback_project import Module
from .capacities import CapacityConstants
from .chararrays import char_arrays
from .const_pointers import enum_declarations
from .ram_scopes import ScalarScopes
from .sbit_bindings import public_names
from .scoped_aliases import declared_names


TARGET = 'STM32F767ZI'
FIX = 'aero15t-spi-dma'
ROLE = 'aero-spi-dma'
SHA256 = 'dc2e2729f8a059a7554f3fd25ef44d1c81de3a10e93a0d4cc326841eaaab32aa'
SPI3_DR = 0x40003C0C
PAR, M0AR, NDTR = 'dma1_s2par', 'dma1_s2m0ar', 'dma1_s2ndtr'
CR, FCR = 'dma1_s2cr', 'dma1_s2fcr'
LISR, LIFCR = 'dma1_lisr', 'dma1_lifcr'
RCC = 'rcc_ahb1enr'
EXTI_PR = 'exti_pr'
SPI_CR1, SPI_CR2 = 'spi3_cr1', 'spi3_cr2'
PIN_CALL = 'gpio_alternate_function_enable ( @ _gpio_module_spi3_pc10_pb4_pb2 )'.split()
REGISTERS = {
    LISR: 0x40026000, LIFCR: 0x40026008, CR: 0x40026040,
    NDTR: 0x40026044, PAR: 0x40026048, M0AR: 0x4002604C, FCR: 0x40026054,
    EXTI_PR: 0x40013C14, 'exti_imr': 0x40013C00, 'exti_rtsr': 0x40013C08, 'exti_ftsr': 0x40013C0C,
    SPI_CR1: 0x40003C00, SPI_CR2: 0x40003C04, 'gpioa_moder': 0x40020000, 'gpioa_afrh': 0x40020024,
    'rcc_apb1enr': 0x40023840, 'rcc_apb2enr': 0x40023844,
}
FIELDS = {
    CR: {'en':0, 'tcie':4, 'pfctrl':5, 'dir0':6, 'dir1':7, 'circ':8, 'pinc':9,
         'minc':10, 'psize0':11, 'psize1':12, 'msize0':13, 'msize1':14,
         'pl0':16, 'pl1':17, 'pburst0':21, 'pburst1':22, 'mburst0':23, 'mburst1':24,
         'chsel0':25, 'chsel1':26, 'chsel2':27},
    FCR: {'dmdis':2},
    RCC: {'dma1en':21},
}
FLAGS = {'feif':16, 'dmeif':18, 'teif':19, 'htif':20, 'tcif':21}
ALIASES = {f'{flag}2_{LISR}_bit': (LISR, bit) for flag,bit in FLAGS.items()}
ALIASES.update({f'c{flag}2_{LIFCR}_bit': (LIFCR, bit) for flag,bit in FLAGS.items()})
ALIASES['en_dma1_s2cr_bit'] = (CR, 0)
ALIASES.update({
    'pr15_bit': (EXTI_PR, 15), 'spi3en_bit': ('rcc_apb1enr', 15), 'syscfgen_bit': ('rcc_apb2enr', 14),
    'spe_spi3_cr1_bit': (SPI_CR1, 6), 'cpol_spi3_cr1_bit': (SPI_CR1, 1),
    'cpha_spi3_cr1_bit': (SPI_CR1, 0), 'ssm_spi3_cr1_bit': (SPI_CR1, 9),
    'rxdmaen_spi3_cr2_bit': (SPI_CR2, 0), 'frxth_spi3_cr2_bit': (SPI_CR2, 12),
    **{f'ds{i}_spi3_cr2_bit': (SPI_CR2, 8+i) for i in range(4)},
})
DIRECT = {SPI_CR1, SPI_CR2, 'exti_imr', 'exti_rtsr', 'exti_ftsr', 'gpioa_moder', 'gpioa_afrh'}
WRITE_ONE = {LIFCR, EXTI_PR}
OWNED = (REGISTERS.keys() - {LISR,LIFCR}) | ALIASES.keys()
WRITE_ZERO = {'dir0','dir1','psize0','psize1','msize0','msize1','chsel0','chsel1','chsel2'}
START, END = {';','begin','then','else','do'}, {';','end','else'}


def plan(inputs, texts):
    from .eth_mmio_f767 import pin_sources

    def reject(message):
        raise ValueError(f'FIX001: {FIX} {message}')

    paths = pin_sources(inputs, texts, {'uspi': SHA256}, reject)
    source = paths['uspi']
    return {'id':FIX, 'version':1, 'stage':'frontend', 'source':source, 'sha256':SHA256,
            'modules':{source:ROLE},
            'behavior':'Bind SPI3 byte receive to linker-managed F767 DTCM and write-one DMA flags'}


def lower(tokens, path, target, project, sfr_unit):
    from .frontend import CompatibilityError

    module = Module(tokens, path)
    keys = module.keys
    starts = [i for i,key in enumerate(keys) if key == M0AR]

    def fail(i, reason):
        raise CompatibilityError(path, tokens[i], 'MP046', reason)

    if target != TARGET or not module.is_unit or len(starts) != 1:
        fail(0, 'SPI3 DMA requires STM32F767ZI and one memory binding')
    start, = starts
    if (start < 6 or keys[start-6] not in START
            or keys[start-5:start+3] != [PAR,':=','@','spi3_dr',';',M0AR,':=','@']
            or keys[start+4:start+10] != ['[','0',']',';',NDTR,':=']
            or keys[start+11:start+12] != [';']):
        fail(start, 'Expected consecutive SPI3 peripheral, memory and byte count assignments')
    buffer_index = start+3
    protected = set(OWNED) | {LISR,LIFCR,'spi3_dr',RCC,'byte','char','system',sfr_unit.lower(),'mikropwmgozf767',PIN_CALL[3]}
    if (module.name in protected or any(key in ('with','class','object','label') for key in keys)
            or any(keys[i] in protected for i in declared_names(module) | enum_declarations(module))):
        fail(start, 'SPI3 DMA requires an unshadowed module scope')
    for dependency, position in module.imports:
        units = [unit for unit in getattr(project,'modules',()) if unit.is_unit and unit.name == dependency]
        if len(units) != 1 or protected & public_names(units[0]):
            fail(position, 'SPI3 DMA register bindings require unambiguous directly imported units')

    scopes = ScalarScopes(module, {}, fail)
    bindings = scopes.names.get(keys[buffer_index], ())
    if len(bindings) != 1 or bindings[0].storage != 'module' or bindings[0].declaration >= start:
        fail(buffer_index, 'SPI3 DMA requires a directly declared global Char array')
    declaration = bindings[0].declaration
    layout = char_arrays(tokens).get(declaration+2)
    if keys[declaration+1] != ':' or layout is None:
        fail(buffer_index, 'SPI3 DMA requires a direct Char array type')
    capacity, type_end, lower_bound = layout
    if (capacity is None or lower_bound != 0 or keys[type_end+1:type_end+2] != [';']
            or keys[type_end+2:type_end+3] in
            (['absolute'],['section'],['external'],['volatile'],['sfr'],['far'])):
        fail(buffer_index, 'SPI3 DMA requires an ordinary zero-based Char array')
    # Explicit ranges contain exactly the declared elements. The legacy
    # capacity-only notation uses the supplied value as the last index.
    max_bytes = capacity if '..' in keys[declaration+2:type_end] else capacity+1
    constants = CapacityConstants(tokens)

    def transfer_count(index):
        try:
            count = constants.expression(index,index+1)
        except ValueError as exc:
            fail(index, f'SPI3 DMA requires a static byte count: {exc}')
        if not 0 < count <= max_bytes:
            fail(index, 'SPI3 DMA byte count exceeds the Char array or is zero')
        return count

    count = transfer_count(start+10)
    def register(name):
        return f'{sfr_unit}.Reg_{name}'

    def replace(first, last, value):
        edits.append((tokens[first].start, tokens[last].end, value))

    edits, members = [], set()
    buffer = tokens[buffer_index].text
    anchor = tokens[type_end+1].end
    edits.append((anchor, anchor, " section '.apc.sram_dtcm';"))
    replace(start-5, start-2, f'{register(PAR)} := ${SPI3_DR:08X}')
    replace(start, start+6, f'{register(M0AR)} := System.PtrUInt(@{buffer}[0])')

    for i, key in enumerate(keys):
        if key == PIN_CALL[0] and keys[i:i+len(PIN_CALL)] == PIN_CALL:
            replace(i,i+len(PIN_CALL)-1,'MikroPWMGozF767.ConfigureSPI3Pins')
            continue
        if start-5 <= i <= start+7:
            continue
        selector = keys[i+2:i+3] if keys[i+1:i+2] == ['.'] else []
        if key not in OWNED and key not in (LISR,LIFCR) and not (key == RCC and selector == ['dma1en']):
            continue
        previous = keys[i-1]
        if previous in ('.','@','^'):
            fail(i, 'SPI3 DMA uses unqualified register names')
        if key == NDTR:
            if previous not in START or keys[i+1:i+2] != [':='] or not END.intersection(keys[i+3:i+4]):
                fail(i, 'SPI3 DMA NDTR requires a direct byte-count store')
            if transfer_count(i+2) != count:
                fail(i+2, 'SPI3 DMA rearm must use the configured byte count')
            replace(i,i+2,f'{register(NDTR)} := {count}')
            continue
        if key == CR and not selector:
            if previous not in START or keys[i+1:i+3] != [':=','0'] or not END.intersection(keys[i+3:i+4]):
                fail(i, 'Whole DMA stream control writes require literal zero')
            replace(i,i,register(CR))
            continue
        if key in DIRECT and not selector:
            replace(i,i,register(key))
            continue
        last = i+2 if selector else i
        binding = ALIASES.get(key)
        if selector:
            bit = FIELDS.get(key, {}).get(selector[0])
            if bit is not None:
                binding = (key,bit)
        if binding is None:
            fail(i, 'Unsupported SPI3 DMA register access')
        name, bit = binding
        value = register(name)
        mask = f'${1<<bit:08X}'
        if keys[last+1:last+2] == [':=']:
            assigned = keys[last+2:last+3]
            if (previous not in START or assigned not in (['0'],['1'])
                    or not END.intersection(keys[last+3:last+4]) or name == LISR):
                fail(i, 'DMA bit stores require a direct literal zero or one')
            if selector and selector[0] in WRITE_ZERO and assigned != ['0']:
                fail(i, 'SPI3 receive requires channel zero and byte peripheral-to-memory transfers')
            if name in WRITE_ONE:
                if assigned != ['1']:
                    fail(i, 'SPI3 and DMA interrupt flags clear only by writing one')
                rhs = mask
            elif assigned == ['1']:
                rhs = f'{value} or {mask}'
            else:
                rhs = f'{value} and not System.LongWord({mask})'
            replace(i,last+2,f'{value} := {rhs}')
        elif name in (LISR, EXTI_PR) and previous == 'if' and keys[last+1:last+2] == ['then']:
            replace(i,last,f'(({value} and {mask}) <> 0)')
        elif name == CR and bit == 0 and keys[i-2:i] == ['while','('] and keys[last+1:last+6] == ['=','1',')','do','nop']:
            replace(i,last,f'({value} and 1)')
        else:
            fail(i, 'Unsupported SPI3 DMA register read')
        if selector:
            members.add(tokens[last].start)
    return edits, members, {tokens[buffer_index].start}
