"""Token-aware, deliberately bounded mikroPascal-to-FPC adapter.

No regex rewriting inside comments or literals. Unsupported storage/interrupt
semantics are rejected before invoking FPC. This is not a full mikroPascal parser.
"""
from dataclasses import dataclass
from bisect import bisect_right
import re


@dataclass(frozen=True)
class Token:
    kind: str
    text: str
    start: int
    end: int
    line: int
    column: int


class CompatibilityError(ValueError):
    def __init__(self, path, token, code, message):
        self.path = str(path)
        self.message = message
        self.code = code
        self.line = token.line
        self.column = token.column
        super().__init__(f'{path}({token.line},{token.column}) Error: {code}: {message}')


def tokenize(source, path='<source>'):
    tokens = []
    i = 0
    line = column = 1
    while i < len(source):
        start, row, col = i, line, column
        ch = source[i]
        if ch.isspace():
            i += 1
            while i < len(source) and source[i].isspace(): i += 1
            kind = 'space'
        elif source.startswith('//', i):
            end = source.find('\n', i)
            i = len(source) if end < 0 else end
            kind = 'comment'
        elif ch == '{' or source.startswith('(*', i):
            opener, closer = ('{', '}') if ch == '{' else ('(*', '*)')
            end = source.find(closer, i + len(opener))
            if end < 0:
                raise CompatibilityError(path, Token('', '', start, start, row, col),
                                         'LEX001', 'Unterminated comment')
            i = end + len(closer)
            kind = 'directive' if source[start+len(opener):].startswith('$') else 'comment'
        elif ch == "'":
            i += 1
            while i < len(source):
                if source[i] in '\r\n': break
                if source[i] == "'":
                    i += 1
                    if i < len(source) and source[i] == "'": i += 1
                    else: break
                else: i += 1
            else:
                raise CompatibilityError(path, Token('', '', start, start, row, col),
                                         'LEX002', 'Unterminated literal')
            if i <= start+1 or source[i-1] != "'":
                raise CompatibilityError(path, Token('', '', start, start, row, col),
                                         'LEX002', 'Unterminated literal')
            kind = 'literal'
        elif ch.isascii() and (ch.isalpha() or ch == '_'):
            i += 1
            while i < len(source) and source[i].isascii() and (source[i].isalnum() or source[i] == '_'): i += 1
            kind = 'id'
        elif source[i:i+2].lower() == '0x' or ch == '$':
            i += 2 if ch == '0' else 1
            digits = i
            while i < len(source) and source[i] in '0123456789abcdefABCDEF': i += 1
            if i == digits:
                raise CompatibilityError(path, Token('', '', start, start, row, col),
                                         'LEX003', 'Hex literal has no digits')
            kind = 'hex'
        elif ch.isdigit():
            i += 1
            while i < len(source) and source[i].isdigit(): i += 1
            kind = 'number'
            if i+1 < len(source) and source[i] == '.' and source[i+1].isdigit():
                kind = 'real_number'
                i += 1
                while i < len(source) and source[i].isdigit(): i += 1
            if i < len(source) and source[i] in 'eE':
                kind = 'real_number'
                i += 1
                if i < len(source) and source[i] in '+-': i += 1
                while i < len(source) and source[i].isdigit(): i += 1
        else:
            i += 1
            if source[start:i+1] in (':=', '<=', '>=', '<>', '..'): i += 1
            kind = 'symbol'
        text = source[start:i]
        tokens.append(Token(kind, text, start, i, row, col))
        count = text.count('\n')
        if count:
            line += count
            column = len(text.rsplit('\n', 1)[1]) + 1
        else: column += len(text)
    return tokens


BLOCKED = {
    'sbit': ('MP003', 'sbit register access is not implemented'),
    'iv': ('MP004', 'Interrupt vector binding is not implemented'),
    'ics': ('MP004', 'Interrupt context policy is not implemented'),
    'volatile': ('MP005', 'Volatile register access must not be discarded'),
    'sfr': ('MP005', 'Special-function register access must not be discarded'),
    'absolute': ('MP006', 'Fixed-address placement requires the target memory profile'),
    'at': ('MP006', 'Fixed-address/bit placement is not implemented'),
    'org': ('MP006', 'Code/data placement is not implemented'),
    'single': ('MP007', 'Use the legacy Real type; Single is not enabled in the compatibility dialect'),
    'double': ('MP007', 'Use the legacy Extended type; Double is not enabled in the compatibility dialect'),
    'qword': ('MP008', 'Use the legacy UInt64 type; QWord is not enabled in the compatibility dialect'),
    'asm': ('MP009', 'Legacy inline assembler is not implemented'),
    'code': ('MP010', 'Legacy storage qualifiers are not implemented'),
    'data': ('MP010', 'Legacy storage qualifiers are not implemented'),
    'idata': ('MP010', 'Legacy storage qualifiers are not implemented'),
}
DIRECT_FUNCTIONS = {'lo': 'MikroLo32', 'hi': 'MikroHi32',
                    'higher': 'MikroHigher32', 'highest': 'MikroHighest32',
                    'bytetohex': 'MikroByteToHex',
                    'longwordtohex': 'MikroLongWordToHex',
                    'longinttohex': 'MikroLongIntToHex',
                    'floattostr': 'MikroFloatToStr',
                    'wordtostr': 'MikroWordToStr', 'ltrim': 'MikroLtrim',
                    'memcpy': 'MikroMemcpy'}


def findings(tokens, allowed_literals=(), allowed_identifiers=(), allowed_members=()):
    result = []
    significant = [t for t in tokens if t.kind not in ('space', 'comment')]
    for i, t in enumerate(significant):
        key = t.text.lower()
        if t.kind == 'id' and key in BLOCKED and t.start not in allowed_identifiers:
            code, message = BLOCKED[key]
            result.append((t, code, message))
        elif t.kind == 'directive':
            result.append((t, 'MP011', 'Compiler directives need an explicit import policy'))
        elif t.kind == 'id' and re.fullmatch(r'b\d+', key) and i and significant[i-1].text == '.' and t.start not in allowed_members:
            result.append((t, 'MP003', 'Register bit-field access is not implemented'))
        elif (t.kind == 'literal' or t.text == '#') and t.start not in allowed_literals:
            result.append((t, 'MP001', 'Literal/character encoding semantics are not implemented'))
    return result


def translate(source, path='<source>', *, project_routines=(), project_strings=(), project_string_types=(), project_records=(), project_char_types=(), project_callbacks=None, project_string_storage=None, project_interrupts=None, extra_edits=(), target=None, libraries=(), ethernet_mmio_role=None, legacy_dwt_sfr=False, legacy_scb_cache_sfr=False, gpio_mmio_role=None, legacy_delay_cycle=False, legacy_sqrt_f4=None, approved_with=None, direct_adxl_gpio=False, goz_window_strtofloat=False, goz_window_vector_real=False, goz_window_atan2=False, goz_window_hal_scalars=False, goz_window_hal_rcc=False, goz_window_hal_word_pointers=False, goz_window_hal_dac_scb=False, goz_window_ether_constants=False, goz_window_ether_casts=None, goz_window_device_sfr=None, goz_window_uart5_rx=False, dtcm_layout=None, shuttle_fixed_sbits=False, uart2_rx_dtcm_layout=None, goz_shuttle_track_stop=False, goz_shuttle_drive_real=False, goz_shuttle_display=False, goz_shuttle_jog_numeric=False, goz_g2t_real=False, goz_g2t_manual=False, goz_g2t_cam=False, fixed_bit_record=None):
    tokens = tokenize(source, path)
    sig = [t for t in tokens if t.kind not in ('space', 'comment')]
    from .goz_window_strtofloat import UNIT as GOZ_REAL_UNIT, verify_call as verify_strtofloat
    decimal_edits, decimal_append = verify_strtofloat(sig) if goz_window_strtofloat else ([],None)
    from .interrupts import InterruptProject
    interrupts=project_interrupts or InterruptProject([source],[path],target)
    irq_edits,irq_allowed,irq_bindings=interrupts.context(source,path,target)
    from .libraries import resolve_libraries,validate_library_names
    library_plan=resolve_libraries(libraries,target)
    validate_library_names(sig,path,library_plan,approved_with=approved_with)
    from .strings import lower_strings
    from .goz_shuttle_display import (STRING_ARRAYS as SHUTTLE_DISPLAY_STRINGS, lower_literals as lower_display_literals,
                                     readonly_text_edits)
    for t in sig:
        if t.kind == 'id' and t.text.lower() in ('mikrobytetohex','mikrolonginttohex','mikrofloattostr','mikrobyteslot','apcgpio','apcreadgpiobit','apcwritegpiobit','apcrambits','apcreadrambit','apcwriterambit','apcreal32outside','apcreal32absdifferenceabove','apcreal32greater','apcint32outside','apctwomaskedwordszero','apcserialbits','apcreadserialbit','apcwriteserialbit','armserialbitsf401'):
            raise CompatibilityError(path, t, 'MP013', 'Identifier is reserved for generated compatibility support')
        if t.kind == 'id' and t.text.lower().startswith(('__apcstring','__apcconcat','__apcarray')):
            raise CompatibilityError(path, t, 'MP015', 'Identifier prefix is reserved for generated string support')
    for t in sig:
        if t.kind=='id' and t.text.lower() in ('apcconstpointers','tapcconstcharpointer','apcmakeconstcharpointer','apcincconstcharpointer','apcdecconstcharpointer','apcconstcharaddress'):
            raise CompatibilityError(path,t,'MP026','Identifier is reserved for readonly pointer support')
    from .record_constants import lower_record_constants
    const_edits,const_literals,const_names,char_constants=lower_record_constants(sig,path,project_string_storage)
    from .uart2_rx_dma_f767 import lower_uart2_rx_dma
    rx_dma_edits,rx_address_starts,dtcm_uart2_rx=lower_uart2_rx_dma(sig,path,libraries,dtcm_layout=uart2_rx_dtcm_layout)
    from .goz_window_uart5_rx import lower as lower_uart5_rx
    uart5_edits, uart5_addresses, dtcm_uart5_rx = lower_uart5_rx(sig,path,goz_window_uart5_rx,target,uart2_rx_dtcm_layout)
    rx_dma_edits.extend(uart5_edits)
    rx_address_starts.update(uart5_addresses)
    from .f767_spi_dma import ROLE as AERO_SPI_DMA_ROLE, lower as lower_spi_dma
    from .goz_window_device_sfr import UNIT as GOZ_SFR_UNIT
    aero_spi_dma = goz_window_device_sfr == AERO_SPI_DMA_ROLE
    spi_members = set()
    if aero_spi_dma:
        spi_edits, spi_members, spi_addresses = lower_spi_dma(sig,path,target,project_string_storage,GOZ_SFR_UNIT)
        rx_dma_edits.extend(spi_edits)
        rx_address_starts.update(spi_addresses)
    from .byte_string_pointer_aliases import lower_byte_string_pointer_aliases
    pointer_alias_edits,checked_pointer_types=lower_byte_string_pointer_aliases(sig,path,project_string_storage)
    from .char_array_pointers import lower_char_array_pointers
    char_pointer_edits, checked_char_pointers = lower_char_array_pointers(sig,path)
    string_edits, literal_starts, fixed_types = lower_strings(sig, path, project_routines, project_strings, project_string_types, project_records, project_char_types,project_string_storage,record_constants=const_names,checked_char_addresses=rx_address_starts,checked_string_pointer_types=checked_pointer_types,approved_with=approved_with,goz_window_strtofloat=goz_window_strtofloat,
        string_arrays=SHUTTLE_DISPLAY_STRINGS if goz_shuttle_display else None, decimal_append=decimal_append,
        fixed_record=fixed_bit_record, checked_char_pointers=checked_char_pointers)
    string_edits.extend(char_pointer_edits)
    string_edits.extend(decimal_edits)
    string_edits.extend(rx_dma_edits)
    string_edits.extend(pointer_alias_edits)
    string_edits.extend(const_edits);literal_starts.update(const_literals)
    from .characters import lower_record_characters
    record_char_edits, record_char_literals = lower_record_characters(sig, path, project_string_storage)
    string_edits.extend(record_char_edits)
    literal_starts.update(record_char_literals)
    from .characters import lower_imported_char_literals
    imported_char_edits, imported_char_literals = lower_imported_char_literals(sig,path,project_string_storage,literal_starts)
    string_edits.extend(imported_char_edits)
    literal_starts.update(imported_char_literals)
    from .ascii import byte_cast_literals
    ascii_edits, ascii_literals = byte_cast_literals(sig)
    string_edits.extend(ascii_edits)
    literal_starts.update(ascii_literals)
    if goz_shuttle_display:
        display_edits,display_literals=lower_display_literals(sig)
        string_edits.extend(display_edits)
        string_edits.extend(readonly_text_edits(sig))
        literal_starts.update(display_literals)
    from .fill_char import lower_fill_char
    fill_edits, fill_literals = lower_fill_char(sig, path, project_string_storage)
    string_edits.extend(fill_edits)
    literal_starts.update(fill_literals)
    from .byte_extractors import lower_byte_destinations
    byte_dest_edits, byte_destinations = lower_byte_destinations(sig, path, target=target,
                                                               project=project_string_storage, dtcm_record=fixed_bit_record)
    string_edits.extend(byte_dest_edits)
    from .byte_constants import lower_byte_constants
    from .aero15t_dtcm import PROFILE as AERO_DTCM_PROFILE
    fixed_byte_owner = fixed_bit_record[0] if fixed_bit_record and fixed_bit_record[1]==AERO_DTCM_PROFILE else None
    byte_edits,byte_literals=lower_byte_constants(sig,path,project_string_storage,char_constants=char_constants,
                                                  fixed_byte_owner=fixed_byte_owner)
    string_edits.extend(byte_edits);literal_starts.update(byte_literals)
    from .const_pointers import lower_const_pointers
    readonly_edits,needs_const_pointers=lower_const_pointers(sig,path,project_string_storage)
    string_edits.extend(readonly_edits)
    from .pointers import lower_pointers
    string_edits.extend(lower_pointers(sig,path,project_callbacks))
    from .unit_headers import match_unit_formal_names
    string_edits.extend(match_unit_formal_names(sig, path))
    from .integer_sqrt import lower_integer_sqrt
    string_edits.extend(lower_integer_sqrt(sig, path, libraries, project_callbacks))
    from .array_pointers import lower_array_pointers
    array_pointer_edits,array_pointer_types,array_pointer_starts=lower_array_pointers(
        sig,path,target,project_string_storage)
    string_edits.extend(array_pointer_edits)
    from .h743_uart_init import LIBRARY as H743_UART_INIT, lower_module_literals
    if H743_UART_INIT in libraries:
        string_edits.extend(lower_module_literals(sig,path))
    from .arrays import lower_arrays
    array_edits,array_types=lower_arrays(sig,path,project_string_storage,array_pointer_starts)
    array_types.update(array_pointer_types)
    string_edits.extend(array_edits)
    type_declarations = ('type ' + ' '.join(f'__APCString{n} = array[0..{n}] of System.Byte;' for n in sorted(fixed_types)) + ' ') if fixed_types else ''
    if array_types:type_declarations+='type '+' '.join(array_types[n] for n in sorted(array_types))+' '
    from .scoped_aliases import allowed_single
    alias_starts = allowed_single(sig, path, project_string_storage)
    from .record_members import allowed_members
    member_starts = allowed_members(sig, path, project_string_storage)
    from .eth_mmio_f767 import G2T_DRIVER, lower as lower_eth_mmio
    eth_edits, eth_starts = lower_eth_mmio(sig, ethernet_mmio_role, target)
    string_edits.extend(eth_edits)
    from .dwt_sfr_f767 import lower as lower_dwt_sfr
    dwt_edits, dwt_starts = lower_dwt_sfr(sig, legacy_dwt_sfr, target)
    string_edits.extend(dwt_edits)
    from .scb_cache_sfr_f767 import lower as lower_scb_sfr
    scb_edits, scb_starts, scb_members = lower_scb_sfr(sig, legacy_scb_cache_sfr, target)
    string_edits.extend(scb_edits)
    member_starts.update(scb_members)
    from .gpio_mmio_f767 import lower as lower_gpio_mmio
    gpio_mmio_edits, gpio_mmio_starts = lower_gpio_mmio(sig, gpio_mmio_role, target)
    string_edits.extend(gpio_mmio_edits)
    fixed_sfr_starts = eth_starts | dwt_starts | scb_starts | gpio_mmio_starts
    from .goz_window_device_sfr import AERO_CRC_ROLE, lower_aero_crc
    aero_crc = goz_window_device_sfr == AERO_CRC_ROLE
    if aero_crc:
        crc_edits, crc_members = lower_aero_crc(sig, path, target)
        string_edits.extend(crc_edits)
        member_starts.update(crc_members)
    if ethernet_mmio_role or gpio_mmio_role or dwt_starts or scb_starts or goz_window_hal_dac_scb or aero_crc or aero_spi_dma:
        implementation = next(t.start for t in sig if t.text.lower() == 'implementation')
        string_edits.append((implementation,implementation,'{$OPTIMIZATION NOCSE} '))
    member_starts.update(spi_members)
    from .absolute_sfr import lower_absolute_sfr
    sfr_edits, sfr_starts = lower_absolute_sfr(sig, path, target, fixed_sfr_starts, project=project_string_storage)
    string_edits.extend(sfr_edits)
    from .volatile_ram import lower_volatile_ram
    volatile_edits, volatile_starts=lower_volatile_ram(sig,path,project_string_storage,approved_with)
    string_edits.extend(volatile_edits)
    from .pointer_casts import lower_typed_pointer_assignments
    string_edits.extend(lower_typed_pointer_assignments(sig,path,project_string_storage))
    from .memory_fill import lower_memory_calls
    string_edits.extend(lower_memory_calls(sig,path,project_string_storage))
    from .ram_sections import section_literals
    sram_literals, sram_edits = section_literals(sig, path, target)
    literal_starts.update(sram_literals)
    string_edits.extend(sram_edits)
    from .absolute_ram import bind_absolute_ram
    fixed_ram, ram_edits, absolute_ram_starts, dtcm_record = bind_absolute_ram(sig, path, target, dtcm_layout=dtcm_layout)
    string_edits.extend(ram_edits)
    if any(lib.id=='clock-registers-h7' for lib in library_plan):
        from .h7_dma_clock import lower_dma_clocks
        from .h7_gpio_inputs import lower_gpio_inputs
        string_edits.extend(lower_dma_clocks(sig, path))
        string_edits.extend(lower_gpio_inputs(sig, path))
        if target == 'STM32H743VI':
            from .h7_gpio_inputs import lower_h743_gpio_words
            string_edits.extend(lower_h743_gpio_words(sig,path,project_string_storage))
    from .h7_sbit_registers import implicit_bits, selected_registers
    from .f401_i2c_bits import implicit_bits as f401_i2c_bits
    peripheral_registers = selected_registers(libraries)
    from .systick import lower_systick
    core_edits,core_starts=lower_systick(sig,path,libraries,project_string_storage)
    string_edits.extend(core_edits)
    member_starts.update(core_starts)
    from .f767_timer_registers import LIBRARY as F767_TIMER_LIBRARY, lower_timer_bits
    timer_starts=set()
    if F767_TIMER_LIBRARY in libraries:
        timer_edits,timer_starts=lower_timer_bits(sig,path,target,project_string_storage,approved_with)
        string_edits.extend(timer_edits)
    from .h7_timer_registers import LIBRARY as H7_TIMER_LIBRARY, lower as lower_h7_timer
    if H7_TIMER_LIBRARY in libraries:
        h7_timer_edits,h7_timer_starts=lower_h7_timer(sig,path,project_string_storage,approved_with)
        string_edits.extend(h7_timer_edits)
        timer_starts.update(h7_timer_starts)
        member_starts.update(h7_timer_starts)
    from .h743_flash import LIBRARY as H743_FLASH_LIBRARY, lower as lower_h743_flash
    if H743_FLASH_LIBRARY in libraries:
        string_edits.extend(lower_h743_flash(sig, path, project_string_storage))
    from .sbits import lower_sbits
    gpio_edits, gpio_starts, needs_gpio, needs_ram_bits, needs_serial_bits = lower_sbits(
        sig, path, target, project_string_storage, member_starts, absolute_ram_starts=absolute_ram_starts,
        direct_adxl_gpio=direct_adxl_gpio, shuttle_fixed_sbits=shuttle_fixed_sbits, approved_with=approved_with,
        goz_shuttle_track_stop=goz_shuttle_track_stop, timer_starts=timer_starts,
        g2t_ethernet_driver=ethernet_mmio_role==G2T_DRIVER, goz_g2t_manual=goz_g2t_manual,
        fixed_bit_record=fixed_bit_record, peripheral_registers=peripheral_registers,
        implicit_peripheral_bits=implicit_bits(libraries) | f401_i2c_bits(libraries))
    string_edits.extend(gpio_edits)
    if {'uart-dma-registers-h7','i2c-registers-h7'}.intersection(libraries):
        from .h7_uart_dma_registers import lower_accesses
        string_edits.extend(lower_accesses(sig,path,explicit_edits=gpio_edits,
                                          uart='uart-dma-registers-h7' in libraries,
                                          i2c='i2c-registers-h7' in libraries))
    from .h743_spi1 import LIBRARY as H743_SPI1_LIBRARY, lower as lower_h743_spi1
    if H743_SPI1_LIBRARY in libraries:
        string_edits.extend(lower_h743_spi1(sig,path))
    from .dma_buffers import lower_dma_buffers
    buffer_edits, buffer_starts = lower_dma_buffers(sig, path, libraries)
    string_edits.extend(buffer_edits)
    from .dma_config import lower_dma_config
    dma_edits, dma_addresses = lower_dma_config(sig, path, libraries, buffer_starts)
    string_edits.extend(dma_edits)
    from .serial_reads import lower_serial_reads
    string_edits.extend(lower_serial_reads(sig, path, libraries, gpio_starts | dma_addresses | buffer_starts))
    from .timer_inputs import lower_timer_inputs
    string_edits.extend(lower_timer_inputs(sig, path, libraries))
    from .timer_tick import lower_timer_tick
    string_edits.extend(lower_timer_tick(sig, path, libraries))
    from .dma1_flags import lower_dma1_flags
    string_edits.extend(lower_dma1_flags(sig, path, libraries))
    from .tim3_pins import lower_tim3_pins
    string_edits.extend(lower_tim3_pins(sig, path, libraries))
    from .dma1_buffers import lower_dma1_buffers
    dma1_buffer_edits, dma1_bindings, dma1_tx = lower_dma1_buffers(sig, path, libraries, target)
    string_edits.extend(dma1_buffer_edits)
    from .dma1_start import lower_dma1_start
    dma1_start_edits, dma1_start_handled = lower_dma1_start(sig, path, libraries, dma1_bindings)
    string_edits.extend(dma1_start_edits)
    from .tim3_registers import lower_tim3_registers
    string_edits.extend(lower_tim3_registers(sig, path, libraries, dma1_start_handled))
    from .dma1_config import lower_dma1_config
    string_edits.extend(lower_dma1_config(sig, path, libraries, dma1_tx))
    from .f401_i2c_cr1 import lower as lower_f401_cr1
    string_edits.extend(lower_f401_cr1(sig, path, libraries, project_callbacks))
    string_edits.extend(irq_edits)
    from .barriers import barrier_blocks
    barrier_starts = barrier_blocks(sig, target)
    from .delay_cycle_f767 import lower as lower_delay_cycle
    delay_edits, delay_asm, delay_immediates = lower_delay_cycle(sig, legacy_delay_cycle, target)
    string_edits.extend(delay_edits)
    literal_starts.update(delay_immediates)
    from .sqrt_f4_f767 import lower as lower_sqrt_f4
    sqrt_edits, sqrt_asm, sqrt_immediates = lower_sqrt_f4(sig, legacy_sqrt_f4, target)
    string_edits.extend(sqrt_edits)
    literal_starts.update(sqrt_immediates)
    from .goz_window_vector_real import lower as lower_vector_real
    vector_edits, vector_types = lower_vector_real(sig,goz_window_vector_real)
    from .goz_shuttle_drive_real import lower as lower_shuttle_drive_real
    drive_edits,drive_types=lower_shuttle_drive_real(sig,goz_shuttle_drive_real)
    vector_edits.extend(drive_edits)
    vector_types.update(drive_types)
    string_edits.extend(vector_edits)
    if goz_shuttle_jog_numeric:
        from .goz_shuttle_display import jog_numeric_edits
        string_edits.extend(jog_numeric_edits(sig))
    if goz_shuttle_track_stop:
        from .goz_shuttle_track_stop import scalar_edits
        string_edits.extend(scalar_edits(sig))
    if goz_g2t_cam:
        from .goz_shuttle_cam_with import findcamhouse_optimization_edits

        string_edits.extend(findcamhouse_optimization_edits(sig))
    from .goz_window_legacy_math import lower_angle
    string_edits.extend(lower_angle(sig,goz_window_atan2))
    if goz_window_hal_scalars:
        from .goz_window_hal_scalar_constants import lower as lower_hal_scalars
        scalar_edits,_ = lower_hal_scalars(sig)
        string_edits.extend(scalar_edits)
    if goz_window_hal_rcc:
        from .goz_window_hal_rcc import UNIT as GOZ_RCC_UNIT, lower as lower_hal_rcc
        string_edits.extend(lower_hal_rcc(sig))
    if goz_window_hal_word_pointers:
        from .goz_window_hal_word_pointers import lower as lower_hal_word_pointers
        string_edits.extend(lower_hal_word_pointers(sig))
    if goz_window_ether_constants:
        from .goz_window_ether_constants import lower as lower_ether_constants
        string_edits.extend(lower_ether_constants(sig))
    if goz_window_ether_casts == 'hal':
        from .goz_window_ether_casts import lower as lower_ether_casts
        string_edits.extend(lower_ether_casts(sig))
    from .goz_shuttle_primitive_with import direction_edit
    string_edits.extend(direction_edit(sig,approved_with))
    if goz_window_ether_casts in ('driver','legacy-driver'):
        from .goz_window_ether_casts import lower_driver
        string_edits.extend(lower_driver(sig,legacy=goz_window_ether_casts=='legacy-driver'))
    if goz_window_ether_casts in ('frames','legacy-frames'):
        from .goz_window_ether_casts import lower_frames
        string_edits.extend(lower_frames(sig,legacy=goz_window_ether_casts=='legacy-frames'))
    hal_delay_nops = set()
    if goz_window_hal_dac_scb:
        from .goz_window_hal_dac_scb import lower as lower_hal_dac_scb
        hal_register_edits,hal_delay_nops = lower_hal_dac_scb(sig)
        string_edits.extend(hal_register_edits)
    from .nop import lower_nop
    string_edits.extend(edit for edit in lower_nop(sig,path,project_string_storage,barrier_starts,approved_with=approved_with)
                        if edit[0] not in hal_delay_nops)
    if goz_window_device_sfr and not (aero_crc or aero_spi_dma):
        from .goz_window_device_sfr import lower as lower_goz_sfr
        goz_sfr_edits,goz_sfr_members = lower_goz_sfr(sig,goz_window_device_sfr,string_edits)
        string_edits.extend(goz_sfr_edits)
        member_starts.update(goz_sfr_members)
    issues = findings(tokens, literal_starts, alias_starts | gpio_starts | irq_allowed | sfr_starts | fixed_sfr_starts | volatile_starts | absolute_ram_starts | barrier_starts | delay_asm | sqrt_asm | vector_types,
                      member_starts | gpio_starts)
    if issues:
        t, code, message = issues[0]
        raise CompatibilityError(path, t, code, message)
    if len(sig) < 3 or sig[0].text.lower() not in ('program', 'unit') or sig[1].kind != 'id' or sig[2].text != ';':
        raise CompatibilityError(path, sig[0] if sig else Token('', '', 0, 0, 1, 1),
                                 'MP012', 'Expected program NAME; or unit NAME;')
    if sig[1].text.lower() in ('mikrotypes', 'mikrocompat', 'mikrostrings', 'apcdevicememory'):
        raise CompatibilityError(path, sig[1], 'MP015', 'Module name is reserved for the compatibility runtime')
    from .argument_constants import check_argument_constants
    check_argument_constants(sig, path)
    for i, t in enumerate(sig):
        if t.kind == 'id' and t.text.lower() in DIRECT_FUNCTIONS:
            if i == 0 or i+1 == len(sig) or sig[i+1].text != '(' or sig[i-1].text.lower() in ('.', 'function', 'procedure'):
                raise CompatibilityError(path, t, 'MP013', 'Reserved compatibility function name outside a direct call')
    is_unit = sig[0].text.lower() == 'unit'
    pos = 3
    mode_directives = '{$mode objfpc}{$modeswitch nestedcomments-}{$H-}{$R-}{$Q-}{$J-}{$PACKRECORDS 4}'
    if (shuttle_fixed_sbits or ethernet_mmio_role==G2T_DRIVER) and target=='STM32F767ZI':
        from .with_scopes import declared_named_labels

        if declared_named_labels(sig,[token.text.lower() for token in sig]):
            mode_directives += '{$GOTO ON}'
    insertion = f' {mode_directives} '
    if is_unit:
        if len(sig) > pos and sig[pos].text.lower() == 'interface':
            insertion = ' '
            edits = [(sig[2].end, sig[2].end, f' {mode_directives} ')]
            pos += 1
            anchor = sig[pos-1].end
        else:
            insertion += 'interface '
            edits = []
            anchor = sig[2].end
        if not any(t.text.lower() == 'implementation' for t in sig):
            raise CompatibilityError(path, sig[0], 'MP014', 'Unit requires implementation section')
    else:
        edits = []
        anchor = sig[2].end
    runtime_uses = 'MikroTypes, MikroCompat, MikroStrings' + (', APCGPIO' if needs_gpio else '') + (', APCRAMBits' if needs_ram_bits else '')
    if needs_serial_bits:runtime_uses += ', APCSerialBits'
    if needs_const_pointers:runtime_uses += ', APCConstPointers'
    if (goz_window_strtofloat or goz_window_vector_real or goz_window_atan2 or goz_shuttle_drive_real
            or goz_shuttle_track_stop or goz_shuttle_jog_numeric or goz_g2t_real):
        runtime_uses += ', '+GOZ_REAL_UNIT
    if goz_window_hal_rcc:
        runtime_uses += ', '+GOZ_RCC_UNIT
    from .device_memory import uses_device_memory
    needs_device_memory = uses_device_memory(sig, target)
    if needs_device_memory:
        runtime_uses += ', APCDeviceMemory'
    if goz_window_device_sfr:
        runtime_uses += ', '+GOZ_SFR_UNIT
    runtime_uses += ''.join(', '+lib.unit for lib in library_plan)
    if len(sig) > pos and sig[pos].text.lower() == 'uses':
        insertion += 'uses ' + runtime_uses + ', '
        # Replace only the keyword; preserve the existing unit list and comments.
        edits.append((anchor, anchor, insertion.removesuffix('uses ' + runtime_uses + ', ')))
        edits.append((sig[pos].start, sig[pos].end, 'uses ' + runtime_uses + ','))
        if type_declarations:
            uses_end = next((t for t in sig[pos+1:] if t.text == ';'), None)
            if uses_end is None:
                raise CompatibilityError(path, sig[pos], 'MP012', 'Unterminated uses clause')
            edits.append((uses_end.end, uses_end.end, ' ' + type_declarations))
    else:
        edits.append((anchor, anchor, insertion + 'uses ' + runtime_uses + '; ' + type_declarations))
    # Match the legacy tokenizer even before PROGRAM/UNIT. The mode directive
    # above resets this switch, so it is also set immediately after MODE.
    edits.append((0, 0, '{$modeswitch nestedcomments-} '))
    from .real_word_casts import lower_real_word_casts
    cast_edits = lower_real_word_casts(sig, path, project_string_storage, (*string_edits, *extra_edits))
    from .extended_narrowing import lower_extended_narrowing
    narrow_edits = lower_extended_narrowing(sig, path, target, project_string_storage,
                                           (*string_edits, *extra_edits, *cast_edits))
    source_edits = [*string_edits, *extra_edits, *cast_edits, *narrow_edits]
    from .trig_integer import lower_trig_integer
    source_edits.extend(lower_trig_integer(sig, path, target, project_string_storage, source_edits))
    from .address_values import lower_address_values
    source_edits.extend(lower_address_values(sig, path, target, project_string_storage, source_edits))
    from .import_char_argument import imported_char_arguments
    source_edits.extend(imported_char_arguments(sig, path, project_string_storage, source_edits))
    edits.extend(source_edits)
    for t in sig:
        if t.kind == 'hex' and t.text[:2].lower() == '0x':
            if not any(start <= t.start and t.end <= end for start,end,_ in source_edits if start < end):
                edits.append((t.start, t.end, '$' + t.text[2:]))
        elif (t.kind == 'id' and t.text.lower() in DIRECT_FUNCTIONS
              and t.start not in byte_destinations and t.start not in buffer_starts):
            edits.append((t.start, t.end, DIRECT_FUNCTIONS[t.text.lower()]))
    result, spans, old, size = [], [], 0, 0
    def append(text, start, end):
        nonlocal size
        if text:
            result.append(text)
            spans.append([size, size+len(text), start, end])
            size += len(text)
    for start, end, replacement in sorted(edits, key=lambda x: (x[0], x[1])):
        if start < old: raise ValueError('Overlapping source edits')
        append(source[old:start], old, start)
        append(replacement, start, end)
        old = end
    append(source[old:], old, len(source))
    generated = ''.join(result)
    return generated, {'source': str(path), 'unit': sig[1].text, 'kind': sig[0].text.lower(),
                       'spans': spans, 'original': source, 'generated': generated, 'requiresGPIO': needs_gpio, 'requiresRAMBits': needs_ram_bits, 'requiresSerialBits': needs_serial_bits,
                       'requiresDeviceMemory': needs_device_memory, 'interrupts': irq_bindings, 'fixedDTCMRecord': dtcm_record,
                       'fixedUART2RxDMABuffer': dtcm_uart2_rx, 'fixedUART5RxDMABuffer': dtcm_uart5_rx,
                       'firstAbsoluteDTCM': min((address for address, _ in fixed_ram.values()), default=None),
                       'sramSections': sorted(set(sram_literals.values()) | ({'dtcm'} if aero_spi_dma else set()))}


def original_location(mapping, line, column):
    generated = mapping['generated']
    starts = [0] + [m.end() for m in re.finditer('\n', generated)]
    offset = min(len(generated), starts[min(max(line-1, 0), len(starts)-1)] + max(column-1, 0))
    spans = mapping['spans']
    index = max(0, bisect_right([s[0] for s in spans], offset)-1)
    gs, ge, os, oe = spans[index]
    orig = os + min(offset-gs, oe-os) if ge-gs == oe-os else os
    prefix = mapping['original'][:orig]
    return prefix.count('\n')+1, len(prefix.rsplit('\n', 1)[-1])+1


def compiler_location(mapping,line,byte_column):
    """FPC counts bytes in generated UTF-8; source maps count decoded characters."""
    lines=mapping['generated'].splitlines(keepends=True)
    current=lines[min(max(line-1,0),len(lines)-1)] if lines else ''
    prefix=current.encode('utf-8')[:max(byte_column-1,0)].decode('utf-8',errors='ignore')
    return original_location(mapping,line,len(prefix)+1)
