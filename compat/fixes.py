"""Explicit, version-pinned source fixes; never edit imported source files.

Each fix is a set of edits to the original token stream. The frontend
includes these in its normal source map. An exact raw-byte SHA is mandatory.
"""
import hashlib
import re
from .adxl_gpio_f401 import FIX as ADXL_GPIO_FIX, SOURCE_SHA256 as GOZ_ADXL_SOFT_SHA256
from .adxl_gpio_f401 import plan as plan_adxl_direct_gpio
from .frontend import tokenize
from .goz_hx711_sign import FIX as HX711_SIGN_FIX, apply as apply_hx711_sign, plan as plan_hx711_sign
from .goz_shuttle_loadpg import FIX as SHUTTLE_LOADPG_FIX, G2T_FIX as G2T_LOADPG_FIX, plan as plan_loadpg
from .goz_shuttle_primitive_with import FIX as SHUTTLE_WITH_FIX, plan as plan_shuttle_with
from .goz_shuttle_display import FIX as SHUTTLE_DISPLAY_FIX, plan as plan_shuttle_display
from .goz_shuttle_cam_with import FIX as SHUTTLE_CAM_FIX, G2T_FIX as G2T_CAM_FIX, plan as plan_shuttle_cam
from .goz_f767_prefix import FIX as F767_PREFIX_FIX, plan as plan_f767_prefix
from .legacy_f767_powergraph import FIX as F767_POWERGRAPH_FIX, plan as plan_f767_powergraph
from .goz_f767_eeprom_regs import FIX as F767_EEPROM_FIX, plan as plan_f767_eeprom
from .goz_shuttle_drive_real import FIX as SHUTTLE_DRIVE_REAL_FIX, plan as plan_shuttle_drive_real
from .goz_shuttle_pwm_predicate import FIX as SHUTTLE_PWM_FIX, plan as plan_shuttle_pwm
from .goz_shuttle_supercycle import FIX as SHUTTLE_SUPERCYCLE_FIX, G2T_FIX as G2T_SUPERCYCLE_FIX, plan as plan_shuttle_supercycle
from .goz_shuttle_ramp_with import FIX as SHUTTLE_RAMP_FIX, plan as plan_shuttle_ramp
from .goz_shuttle_legacy_trig import FIX as SHUTTLE_TRIG_FIX, G2T_FIX as G2T_TRIG_FIX, plan as plan_legacy_trig
from .goz_shuttle_track_stop import FIX as SHUTTLE_TRACK_STOP_FIX, plan as plan_shuttle_stop
from .goz_g2t_primitive_with import FIX as G2T_WITH_FIX, plan as plan_g2t_with
from .goz_window_commands import FIX as WINDOW_COMMAND_FIX, plan as plan_window_commands
from .goz_window_envelopes import FIX as WINDOW_ENVELOPE_CRC_FIX, plan as plan_window_envelope_crc
from .goz_window_ether_casts import CHECKSUM_FIX as WINDOW_INTERNET_CHECKSUM_FIX, SHARED_FIX as F767_ETHER_CAST_FIX, WINDOWS_IP_FIX as F767_WINDOWS_IP_FIX
from .goz_window_io import FIX as WINDOW_COMPACT_IO_FIX, plan as plan_window_io
from .goz_window_startup_fp import FIX as WINDOW_STARTUP_FP_FIX, plan as plan_window_startup_fp
from .goz_window_tcp_control import FIX as WINDOW_TCP_CONTROL_FIX, plan as plan_window_tcp_control
from .goz_window_usart_division import FIX as WINDOW_USART_DIV_FIX, plan as plan_window_usart_division
from .modbus_counts import AERO as AERO_MODBUS_FIX, WINDOW as WINDOW_MODBUS_FIX, plan as plan_modbus_counts
from .h743_legacy_clock import FIX as H743_CLOCK_FIX, plan as plan_h743_legacy_clock
from .h743_legacy_double import FIX as H743_DOUBLE_FIX, plan as plan_h743_legacy_double
from .h743_legacy_dmamux import FIX as H743_DMAMUX_FIX, plan as plan_h743_legacy_dmamux
from .goz_window_legacy_math import H743_FIX as H743_LIBPROC_MATH_FIX
from .roket_i2c4_bdma import FIX as ROKET_BDMA_FIX, plan as plan_roket_bdma
from .roket_d2_dma import FIX as ROKET_D2_FIX, plan as plan_roket_d2
from .roket_sd_idma import EDF_FIX as ROKET_EDF_BUFFER_FIX, FIX as ROKET_SD_IDMA_FIX, plan as plan_roket_sd_idma
from .h743_quaternion_constref import FIX as H743_CONSTREF_FIX, plan as plan_h743_constref

CRC_SHA256 = '4d219c1d02822d1e5ffef06512ebca3191cfd521e621c1119c58a729cee558df'
CRC16_AERO_SHA256 = '1a3757677a9c8922f48902a772402be20bb2000e3ecc5d213b5384a6da77c072'
GOZ_TIMING_SHA256 = '36c49ad9f5ef4394c0c96d9346b078353d27e8e9f9c6c8da1078ab6e8d038e40'
GOZ_ADXL_SHA256 = '7166edf2d829c73deb238bb94ae5fc0f1295b9d2901b2e0af2df7b3160b3fe85'
GOZ_MAIN_SHA256 = '992f5f29c8eba802b4eb1a320b168d8b980401cb63c76b92559e83b8e6a06f58'
GOZ_REAL32 = {
    GOZ_ADXL_SOFT_SHA256: (
        'uADXL345Soft',
        tuple((f'real(Acc{axis}Sum/cCountFilter)', f'(real(Acc{axis}Sum)/real(cCountFilter))',
               2 if axis == 'X' else 1) for axis in 'XYZ'),
    ),
    '12effd88b3f664492613873558e20b8fe7139a1e395dfb58aa84aad9c8cadc1c': (
        'uHX711',
        (
            ('*2.25e-9', '*real(2.25e-9)', 3),
            ('*3.07598e-6+0.0295', '*real(3.07598e-6)+real(0.0295)', 1),
            ('*0.0000151209-0.4288', '*real(0.0000151209)-real(0.4288)', 1),
        ),
    ),
}
GOZ_TIM3_PWM_SHA256 = '7ee60261665499ec895f0d067c43bdc1065f4edfd48b767d12770062e9d51380'
GOZ_TELEMETRY_SHA256 = '2054b5bf4c05695bb17280bca721226f16cbc47ce39bdfb3df2864cad4e4e1e6'
GOZ_WINDOW_ETH_SHA256 = 'b970e9371e4f1deddb83876e46bde060b4b0d2a5f7d24b90792e5426cd456047'
GOZ_WINDOW_INPUT_CRC_SHA256 = '20de24770c9354cc3edd92c396b60ca86485c88b85fa55c771f5929c593597d6'
GOZ_WINDOW_HAL_SHA256 = '73e9c2a117cfaf74a231ecead46694e882e5f136546b45c03eea8a463d013588'
GOZ_WINDOW_MOVE_HEADER = 'Procedure Move(Src,Tgt : ^Byte; Size : DWord );'
GOZ_WINDOW_FILLCHAR_HEADER = 'Procedure FillChar (Src : ^Byte; Size : DWord; Value : Byte);'
GOZ_WINDOW_SET_HEADER = 'Procedure __Set(Addr , Value : DWord );'
GOZ_WINDOW_MOVEEX_HEADER = 'Procedure MoveEx ( Src,TgtBase : ^Byte; TgtOfs , Size : DWord);'
ETH_ADDRESS_SOURCES = (
    GOZ_WINDOW_ETH_SHA256,
    'f37cd0620c5116b9c074e2ac5cdefab4b89cc34d750b395d2c9c7df2091a7ab5',  # Aero15t
    '131af4982b50cb1d75fe7467e4b59c97e312eb0cf4a84e423068102c3b7584bb',  # GOZ-Shuttle
    '1891759acbbed3728dfc75fea7090d45021fe0b1fd520486665d4fda3397de47',  # GOZ-G2T
)
SERVO_FLASH_SHA256 = '6f77554c7dc4201b0e89bcbba9fa52b88d011ef07389c6bdb38bf034010363f2'
FIX_NAMES = (H743_CLOCK_FIX,H743_DOUBLE_FIX,H743_DMAMUX_FIX,H743_LIBPROC_MATH_FIX,ROKET_BDMA_FIX,ROKET_D2_FIX,ROKET_SD_IDMA_FIX,ROKET_EDF_BUFFER_FIX,H743_CONSTREF_FIX,'roket-edf-scale-literals','crc32-bounds','crc16-word-count','goz-systick-reload','goz-adxl-hardware-i2c', ADXL_GPIO_FIX,
             'goz-uart-startup','goz-real32',HX711_SIGN_FIX,'goz-share-pwm-cases','goz-pack-telemetry','goz-share-mode-reply',
             'goz-share-greeting','goz-codex-greeting','goz-clear-tim3-buffers','goz-direct-command-bytes',
             'goz-share-timer-mode-setup','goz-share-pwm-scales','goz-compact-dshot','goz-window-ether-addresses',
             'ether-address-copies','goz-window-move','goz-window-hal-byte-access','goz-window-fillchar',
             'goz-window-ether-mmio','goz-shuttle-ether-mmio','goz-g2t-ether-mmio','aero15t-ether-mmio','goz-window-ether-constants','goz-window-ether-casts',F767_ETHER_CAST_FIX,F767_WINDOWS_IP_FIX,'goz-window-device-sfr','aero15t-crc-sfr','aero15t-spi-dma','goz-shuttle-uart2-sfr','goz-g2t-serial-sfr','aero15t-uart5-sfr','aero15t-usart2-sfr','goz-g2t-indexed-word-bytes','goz-g2t-drive-odometry','goz-g2t-monitor-display','goz-g2t-geometry-real','goz-g2t-hash-track',WINDOW_MODBUS_FIX,AERO_MODBUS_FIX,WINDOW_COMPACT_IO_FIX,'goz-window-hal-set','goz-window-dwt','goz-window-scb-cache-sfr',
             'goz-window-gpio-mmio','goz-window-hal-scalar-constants','goz-window-hal-rcc','goz-window-hal-word-pointers','goz-window-hal-dac-scb','goz-window-moveex','goz-window-delay-cycle','goz-window-sqrt-f4',
             'goz-window-compile-with','goz-shuttle-compile-with','goz-g2t-compile-with','aero15t-compile-with','goz-window-strtofloat','goz-shuttle-strtofloat','goz-g2t-strtofloat','aero15t-strtofloat','goz-window-vector-real','goz-shuttle-vector-real','goz-g2t-vector-real','aero15t-vector-real','aero15t-real-declarations','aero15t-real-to-int','aero15t-coordinate-table','aero15t-timers-init','aero15t-can-cycle','goz-window-uart5-rx','goz-g2t-uart5-rx','aero15t-uart5-rx',
             'goz-window-atan2','goz-window-position-char','goz-shuttle-atan2','goz-shuttle-position-char','goz-g2t-atan2','goz-g2t-position-char','aero15t-atan2','aero15t-position-char', SHUTTLE_LOADPG_FIX, G2T_LOADPG_FIX, SHUTTLE_WITH_FIX, G2T_WITH_FIX, SHUTTLE_RAMP_FIX, SHUTTLE_DISPLAY_FIX, SHUTTLE_CAM_FIX, G2T_CAM_FIX, F767_PREFIX_FIX, F767_POWERGRAPH_FIX, F767_EEPROM_FIX, SHUTTLE_DRIVE_REAL_FIX, SHUTTLE_PWM_FIX, SHUTTLE_SUPERCYCLE_FIX, G2T_SUPERCYCLE_FIX, 'goz-g2t-main-level', 'goz-g2t-lidar-startup', SHUTTLE_TRACK_STOP_FIX, SHUTTLE_TRIG_FIX, G2T_TRIG_FIX, WINDOW_USART_DIV_FIX, WINDOW_STARTUP_FP_FIX, WINDOW_COMMAND_FIX, WINDOW_TCP_CONTROL_FIX, WINDOW_ENVELOPE_CRC_FIX, 'goz-window-input-crc-inline', WINDOW_INTERNET_CHECKSUM_FIX, 'servo-flash-addresses')


def fixed_width_edit(source, start, end, lines=()):
    lines = iter(lines)

    def pad(match):
        line = next(lines, '')
        assert len(line) <= len(match[0])
        return line.ljust(len(match[0]))

    replacement = re.sub(r'[^\r\n]+', pad, source[start:end])
    assert next(lines, None) is None
    return start, end, replacement


def fit_fixed_width_edit(source, start, stop, lines):
    """Fit generated lines into the pinned line and column budgets."""
    fitted = []
    remaining = iter(lines)
    line = next(remaining)
    for old in re.findall(r'[^\r\n]+', source[start:stop]):
        if line is None:
            break
        if len(line) <= len(old):
            fitted.append(line)
            line = next(remaining, None)
        else:
            fitted.append('')
    assert line is None
    return fixed_width_edit(source, start, stop, fitted)


def goz_adxl_edits(source):
    """Keep offsets stable while removing the obsolete DMA implementation."""
    edits = []

    def remove_block(first, next_block):
        start = source.index(first)
        edits.append(fixed_width_edit(source, start, source.index(next_block, start)))

    remove_block('Function WaitLast:boolean;', 'Procedure ADXL345Init;')
    start = source.index('Procedure I2C1_Write_DMA(')
    edits.append(fixed_width_edit(source, start, source.index('end;', start)+4, (
        'Procedure WriteADXLPage(addr: word; buf: ^byte; cnt: byte);',
        'begin',
        '  if APCI2C1Write(addr,',
        '      buf, cnt) <> i2c1Ok',
        '  then Halt(211);',
        'end;',
    )))
    remove_block('  I2C_Set_Active(', '  ADXL345DevAddr :=')
    call = 'I2C1_Write_DMA(ADXL345DevAddr'
    start = source.index(call)
    edits.append(fixed_width_edit(source, start, start+len('I2C1_Write_DMA'), ('WriteADXLPage ',)))
    return edits


def goz_compact_dshot_edits(source):
    entry = source.rindex('Procedure SaveChanel(var arTIM3Ch:tarTIM;varW:word);')
    declarations = '  csum_data,crc:word;'
    first = source.index(declarations, entry)
    last = source.index('  i:byte;', first)+len('  i:byte;')
    locals_edit = fixed_width_edit(source, first, last, ('  Frame,crc:dword;', ' i:dword;'))
    first = source.index('  csum_data:= (varW shl 1)or 0;', last)
    last = source.index('\nend;', first)+1
    body_edit = fixed_width_edit(source, first, last, (
        '  Frame:=(varW shl 1);',
        '  crc:=(Frame shr 4) xor Frame;',
        '  crc:=(crc xor (crc shr 8)) and $0F;',
        '  Frame:=(Frame shl 20)',
        '       or (crc shl 16);',
        '  for i:=0 to 15 do',
        ' begin',
        '    if LongInt(Frame)<0',
        '  then arTIM3Ch[i]:=VarCW1',
        '    else arTIM3Ch[i]:=VarCW0;',
        '   Frame:=Frame shl 1;',
        '  end;',
    ))
    return [locals_edit, body_edit]


def goz_uart_startup_edits(source):
    """Start the UART/DMA before RecBufToBuffer submits the first frame."""
    lines = (
        ('  RecBufToBuffer(RecBuf,Buffer);', '  InitMainTimer();'),
        ('/////////////////////////////////////////////', '  USART1DMA2init();'),
        ('  InitMainTimer();', '  RecBufToBuffer('),
        ('  USART1DMA2init();', '    RecBuf,Buffer);'),
    )
    return [fixed_width_edit(source, source.index(before), source.index(before)+len(before), (after,))
            for before, after in lines]


def plan_goz_real32(inputs, source_texts, edits, applied):
    sources = {}
    for path, text in zip(inputs, source_texts):
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if digest not in GOZ_REAL32:
            continue
        if digest in sources or raw.decode('cp1251') != text:
            raise ValueError(f'FIX001: Duplicate or changed source for goz-real32: {path}')
        sources[digest] = path, text
    for digest, (unit, replacements) in GOZ_REAL32.items():
        if digest not in sources:
            raise ValueError(f'FIX001: goz-real32 requires unchanged {unit} source, SHA-256 {digest}')
        path, text = sources[digest]
        for original, replacement, expected in replacements:
            matches = list(re.finditer(re.escape(original), text))
            if len(matches) != expected:
                raise ValueError(f'FIX001: Unexpected goz-real32 expression count in {path}')
            edits.setdefault(path, []).extend((match.start(), match.end(), replacement) for match in matches)
        applied.append({'id':'goz-real32', 'version':1, 'source':str(path), 'sha256':digest,
                        'behavior':'Use the binary32 operand and literal widths confirmed in the native telemetry code'})


def goz_share_pwm_cases_edits(source):
    start = source.index('Procedure SetPWMTimer(varW1,varW2,varW3,varW4:word);')
    end = source.index('    cReg_MultiShot:begin', start)
    pwm_cases = list(re.finditer(r'^    (cReg_PWM\d+):begin\r?\n(.*?)^    end;', source[start:end],
                                 re.MULTILINE | re.DOTALL))
    expected = [f'cReg_PWM{rate}' for rate in (50, 100, 200, 300, 400, 500)]
    assert [case[1] for case in pwm_cases] == expected
    assert len({case[2] for case in pwm_cases}) == 1
    assert all(not source[start + left.end():start + right.start()].strip()
               for left, right in zip(pwm_cases, pwm_cases[1:]))
    return [fixed_width_edit(source, start + case.start(), start + case.end(), (f'    {case[1]},',))
            for case in pwm_cases[:-1]]


def goz_clear_tim3_buffers_edits(source):
    """Reuse the halfword clear loop and keep all four buffers in source order."""
    start = source.rindex('Procedure Tim3DMAInit;')
    stop = source.index('  RCC_APB1ENR.TIM3EN := 1;', start)
    expected = ['Procedure Tim3DMAInit;', 'var', 'i:word;', 'begin'] + [
        f'for i:=0 to cArCount-1 do arTIM3Ch{i}[i]:=0;//0xFFFF;'
        for i in range(1, 5)
    ]
    assert [line.strip() for line in source[start:stop].splitlines() if line.strip()] == expected
    return [fixed_width_edit(source, start, stop, (
        'Procedure Clear(var D:',
        '',
        'tarTIM',
        ');var',
        '  j:LongWord; begin for j:=0 to cArCount-1 do',
        '    D[j]:=0; end; Procedure Tim3DMAInit; begin',
        '    Clear(arTIM3Ch1); Clear(arTIM3Ch2);',
        '    Clear(arTIM3Ch3); Clear(arTIM3Ch4);',
    ))]


def goz_share_timer_mode_setup_edits(source):
    """Move the identical TIM3 SetRegTimer writes after exact mode selection."""
    header = 'Procedure SetRegTimer(RegRab:Dword);'
    start = source.rindex(header)
    select = source.index('  case RegRab of', start)
    end_select = source.index('  end;\r\nend;', select)
    stop = end_select + len('  end;\r\nend;')
    arms = list(re.finditer(r'(?ms)^    (cReg_\w+):begin\r?\n(.*?)^    end;',
                            source[select:end_select]))
    names = [entry[1] for entry in arms]
    assert names == [
        *(f'cReg_PWM{rate}' for rate in (50, 100, 200, 300, 400, 500)),
        'cReg_DShot150', 'cReg_DShot300', 'cReg_DShot600',
        'cReg_MultiShot', 'cReg_OneShot42', 'cReg_OneShot125',
    ]

    def assignments(text):
        text = re.sub(r'//[^\r\n]*', '', text)
        return [''.join(part.split()) for part in text.split(';') if part.strip()]

    channels = [f'TIM3_CCR{i}:=0' for i in range(1, 5)]
    update = [*channels, 'UG_TIM3_EGR_bit:=1']
    start_timer = 'CEN_TIM3_CR1_bit:=1'
    streams = (4, 5, 7, 2)
    start_dma = ['URS_TIM3_CR1_bit:=1', 'UDIS_TIM3_CR1_bit:=0', start_timer,
                 *(f'EN_DMA1_S{i}CR_bit:=1' for i in streams)]
    reset = [*(f'EN_DMA1_S{i}CR_bit:=0' for i in streams), 'CEN_TIM3_CR1_bit:=0',
             *(f'TIM3_CCR{i}:=0xFFFF' for i in range(1, 5)), 'TIM3_CNT:=0']
    assert assignments(source[start+len(header):select].split('begin', 1)[1]) == reset

    lines = [header, 'var Psc, Top, Pulse0, Pulse1: Word;', 'begin',
             *(f'  {statement};' for statement in reset),
             '  Psc:=0; Pulse0:=0; Pulse1:=0;', '  case RegRab of']
    for name, body in (entry.groups() for entry in arms):
        psc, top, *rest = assignments(body)
        register, prescaler = psc.split(':=')
        assert register == 'TIM3_PSC' and prescaler in ('28-1', '1-1')
        register, period = top.split(':=')
        assert register == 'TIM3_ARR'
        lines.extend((f'    {name}:begin', f'      Top:={period};'))
        if prescaler != '1-1':
            lines.append(f'      Psc:={prescaler};')
        if name.startswith('cReg_DShot'):
            pulse0, pulse1, *rest = rest
            assert pulse0.startswith('VarCW0:=') and pulse1.startswith('VarCW1:=')
            assert int(pulse1.split(':=')[1]) > 0
            lines.extend((f'      Pulse0:={pulse0.split(":=")[1]};',
                          f'      Pulse1:={pulse1.split(":=")[1]};'))
            assert rest == [*update, *start_dma]
        else:
            assert rest == [*update, start_timer]
        lines.append('    end;')
    lines.extend(('  else Exit;', '  end;',
                  '  TIM3_PSC:=Psc;', '  TIM3_ARR:=Top;',
                  '  if Pulse1<>0 then begin', '    VarCW0:=Pulse0;', '    VarCW1:=Pulse1;', '  end;',
                  *(f'  {statement};' for statement in update),
                  '  if Pulse1<>0 then begin', *(f'    {statement};' for statement in start_dma),
                  '  end else begin', f'    {start_timer};', '  end;', 'end;'))

    return [fit_fixed_width_edit(source, start, stop, lines)]


def goz_share_pwm_scales_edits(source):
    """Reuse the compare-update path for the verified PWM and OneShot scales."""
    header = 'Procedure SetPWMTimer(varW1,varW2,varW3,varW4:word);'
    start = source.index(header)
    stop = source.index('\r\n\r\n\r\nend.', start)
    body = source[start:stop]
    scalars = dict(zip(
        (*(f'cReg_PWM{rate}' for rate in (50, 100, 200, 300, 400, 500)),
         'cReg_MultiShot', 'cReg_OneShot42', 'cReg_OneShot125'),
        [(2000, '3')]*6 + [(300, '7'), (2000, '3.528'), (2000, '10.5')],
    ))
    arms = list(re.finditer(r'(?ms)^    (cReg_\w+):begin\r?\n(.*?)^    end;', body))
    assert [arm[1] for arm in arms] == [*scalars, 'cReg_DShot600']
    for name in scalars:
        arm, = (item for item in arms if item[1] == name)
        limit, factor = scalars[name]
        expected = [f'ifvarW{i}>{limit}thenTIM3_CCR{i}:=0elseTIM3_CCR{i}:=varW{i}*{factor};'
                    for i in range(1, 5)]
        assert [''.join(line.split()) for line in arm[2].splitlines() if line.strip()] == expected
    dshot = arms[-1][2].split('{', 1)[0].split()
    assert dshot == [f'gvarW{i}:=varW{i};' for i in range(1, 5)]

    # For 0..2000, floor(x * 441/125) = (x * 924845) shr 18.
    lines = [header, 'var Limit, Shift: Word; Factor: DWord;', 'begin',
             '  Shift:=0;', '  case RegRab of',
             *(f'    cReg_PWM{rate},' for rate in (50, 100, 200, 300, 400)),
             '    cReg_PWM500:begin Limit:=2000; Factor:=3; end;',
             '    cReg_MultiShot:begin Limit:=300; Factor:=7; end;',
             '    cReg_OneShot42:begin',
             '      Limit:=2000; Factor:=924845; Shift:=18;', '    end;',
             '    cReg_OneShot125:begin',
             '      Limit:=2000; Factor:=21; Shift:=1;', '    end;',
             '    cReg_DShot150, cReg_DShot300, cReg_DShot600:begin',
             *(f'      gvarW{i}:=varW{i};' for i in range(1, 5)),
             '      Exit;', '    end;', '  else Exit;', '  end;']
    for i in range(1, 5):
        lines.extend((f'  if varW{i}>Limit then varW{i}:=0 else',
                      f'    varW{i}:=Word((DWord(varW{i})*Factor) shr Shift);',
                      f'  TIM3_CCR{i}:=System.Word(varW{i});'))
    lines.append('end;')
    return [fit_fixed_width_edit(source, start, stop, lines)]


def goz_pack_telemetry_edits(source):
    """Copy the contiguous field spans in the pinned telemetry layout."""
    start = source.index('  nn:=Sizeof(RecBuf.h0);')
    stop = source.index('  nn:=Sizeof(RecBuf.b17);', start)
    stop = source.index('\n', stop)
    expected_fields = ['h0', 'h1', 'h2', 'len', 'fun',
                       'Volts', 'Current', 'G1', 'Thrust', 'TorqueLeft', 'RPM_Electr', 'RPM_Opt',
                       *(f'b{i}' for i in range(13)), 'Gx', 'Gy', 'Gz', 'Vib',
                       'b13', 'b14', 'b15', 'b16', 'TorqueRight', 'b17']
    copies = re.findall(r'nn:=Sizeof\(RecBuf\.(\w+)\);\s*memcpy\(@Buffer\[st\],\s*'
                        r'@RecBuf\.\1,\s*nn\);\s*st:=st\+nn;', source[start:stop])
    assert copies == expected_fields
    groups = ((0, 'h0', 5), (5, 'Volts', 41), (46, 'Gx', 12), (58, 'TorqueRight', 5))
    statements = [f'  memcpy(@Buffer[{offset}], @RecBuf.{field}, {width});'
                  for offset, field, width in groups]
    statements.append('  st:=63;')
    declaration = '  nn,st:word;'
    init = '  st:=0;'
    local = source.rindex(declaration, 0, start)
    init_at = source.index(init, local, start)
    return [fixed_width_edit(source, local, local + len(declaration), ('  st:word;',)),
            fixed_width_edit(source, init_at, init_at + len(init)),
            fixed_width_edit(source, start, stop, statements)]


def goz_share_mode_reply_edits(source):
    """Use one packed table for the pinned mode reply bytes and key lookup."""
    routine = source.rindex('Procedure TransDev1585Data(brw:byte);')
    start = source.index('          case RegRab of', routine)
    stop = source.index('          SendBufUSART1DMA2(@StrRegRab,SizeOf(StrRegRab));', start)
    body = source[start:stop]
    arm = (r'(?m)^            cReg_(\w+):begin\r?\n'
           r'              SendBufUSART1DMA2\(@(cFUN6_\1),SizeOf\(\2\)\);\r?\n'
           r'            end;')
    cases = list(re.finditer(arm, body))
    names = [case[1] for case in cases]
    assert names == [
        'PWM50', 'PWM100', 'PWM200', 'PWM300', 'PWM400', 'PWM500',
        'DShot150', 'DShot300', 'DShot600', 'MultiShot', 'OneShot42', 'OneShot125',
    ]
    assert re.sub(arm, '', body).split() == ['case', 'RegRab', 'of', 'end;']

    declaration = r'(?m)^  cFUN6_(\w+):\s*array\[0\.\.(\d+)\] of byte = \(([^\r\n]+)\);'
    arrays = list(re.finditer(declaration, source[:routine]))
    assert [entry[1] for entry in arrays] == names
    table_start, table_end = arrays[0].start(), arrays[-1].end()
    assert re.sub(declaration, '', source[table_start:table_end]).strip() == ''
    offsets, packets = [0], []
    for name, bound, contents in (entry.groups() for entry in arrays):
        # The arrays have no uses beyond their declarations and the replaced sends.
        assert len(re.findall(rf'\bcFUN6_{name}\b', source)) == 3
        parts = [token for token in tokenize(contents) if token.kind != 'space']
        assert all(token.text == ',' for token in parts[1::2])
        values = [ord(token.text[1]) if token.kind == 'literal' and len(token.text) == 3
                  else int(token.text, 0) for token in parts[::2]]
        assert len(values) == int(bound) + 1 and all(0 <= value <= 255 for value in values)
        packets.append(','.join(map(str, values)))
        offsets.append(offsets[-1] + len(values))

    keys = [f'cReg_{name}' for name in names]
    table = [f'  ModeKey: array[0..{len(keys)-1}] of DWord = (',
             '    ' + ','.join(keys[:6]) + ',',
             '    ' + ','.join(keys[6:]) + ');',
             f'  ModePos: array[0..{len(keys)}] of Word = ({",".join(map(str, offsets))});',
             f'  ModeData: array[0..{offsets[-1]-1}] of Byte = (']
    table.extend('    ' + ','.join(packets[i:i+2]) + (',' if i+2 < len(packets) else ');')
                 for i in range(0, len(packets), 2))
    local = '  dw:dword;'
    index = source.index(local, routine, start)
    return [
        fixed_width_edit(source, table_start, table_end, table),
        fixed_width_edit(source, index, index + len(local), ('  i:dword;',)),
        fixed_width_edit(source, start, stop, (
            f'    for i:=0 to {len(keys)-1} do',
            '      if RegRab=ModeKey[i]',
            '      then begin',
            '',
            '        SendBufUSART1DMA2(',
            '          @ModeData[ModePos[i]], ModePos[i+1]-ModePos[i]);',
            '        Break;',
            '      end;',
        )),
    ]


def goz_share_greeting_edits(source):
    """Reuse the original public Flash strings and send their exact payload lengths."""
    from .literals import constant_string

    declarations = list(re.finditer(
        r"(?m)^  (cInit\d) : string\[(\d+)\]\s+= ([^\r\n;]+);", source))
    names = [entry[1] for entry in declarations]
    assert names == [f'cInit{i}' for i in range(6)]
    lengths = []
    for _, capacity, literal in (entry.groups() for entry in declarations):
        tokens = [token for token in tokenize(literal) if token.kind != 'space']
        length = len(constant_string(tokens, allow_hex_codes=True))
        assert 0 < length <= int(capacity) <= 255
        lengths.append(length)

    # Reuse the column guide after the original public initializers for the
    # size table. Keep the pointer table private, ahead of RecBufToBuffer.
    sizes = source.index(' //   0    1 ', declarations[-1].end())
    sizes_end = source.index('\r', sizes)
    guide_start = source.index('//', source.index('end;', source.index('Procedure CalCRC')))
    guide_end = source.index('Procedure RecBufToBuffer', guide_start)
    assert all(line.startswith('//') for line in source[guide_start:guide_end].splitlines())

    routine = source.rindex('Procedure Dev1585RealTime;')
    begin = source.index('begin', routine)
    receive = source.index('  end else', begin)
    assert source[begin:receive].count('TransDev1585Data(UART1ResiveBuf[UART1EndBuf]);') == 1
    send = source.index('    SendBufUSART1DMA2(@cInit0,Length(cInit0));', receive)
    after = source.index('    TimerHello  := 5000 div 20;', send)
    expected = [f'SendBufUSART1DMA2(@{name},Length({name}));Delay_ms(10);' for name in names]
    assert source[send:after].split() == expected
    return [
        fixed_width_edit(source, sizes, sizes_end,
                         (f' HelloSizes: array[0..5] of Byte = ({",".join(map(str, lengths))});',)),
        fixed_width_edit(source, guide_start, guide_end, (
            'const HelloPtr:array[0..5] of pointer=(@cInit0,',
            '  @cInit1,@cInit2,',
            '  @cInit3,@cInit4,',
            '  @cInit5);',
        )),
        fixed_width_edit(source, begin, receive, (
            'var',
            '  i:Byte; begin if UART1StrBuf<>',
            '  UART1EndBuf then begin TransDev1585Data(',
            '',
            '    UART1ResiveBuf[',
            '    UART1EndBuf]); Inc(UART1EndBuf); if',
            '    UART1EndBuf>=',
            '',
            '    UART1LengthResiveBuf then',
            ' UART1EndBuf:=0; TimerOnline:=',
            ' 500 div 20; Demo:=2;',
        )),
        fixed_width_edit(source, send, after, (
            '    for i:=0 to 5 do begin',
            '      SendBufUSART1DMA2(HelloPtr[i],HelloSizes[i]);',
            '      Delay_ms(10);',
            '    end;',
        )),
    ]


def goz_direct_command_bytes_edits(source):
    """Emit the native byte stores for the pinned DWord and four Word destinations."""
    record = source.index('  tRecBuf = record')
    comment = source.rindex('  // ', 0, record)
    comment_end = source.index('\r', comment)
    edits = [fixed_width_edit(source, comment, comment_end, ('  PWire = System.PByte;',))]
    destinations = [('RegRab', range(4))]
    destinations.extend((f'varW{i+1}', range(2*i, 2*i+2)) for i in range(4))
    selectors = ('Lo', 'Hi', 'Higher', 'Highest')
    for name, indices in destinations:
        for byte_index, index in enumerate(indices):
            selector = selectors[byte_index]
            pattern = rf'(?mi)^ +{selector}\({name}\)[ \t]*:= *arData\[{index}\];'
            match, = re.finditer(pattern, source)
            pointer = f'PWire(@{name})'
            if byte_index:
                pointer = f'({pointer}+{byte_index})'
            edits.append(fixed_width_edit(source, match.start(), match.end(),
                                          (f'{pointer}^:=arData[{index}];',)))
    return edits


def ether_address_edits(source):
    """Keep the original word/halfword copy order even when RAM spans overlap."""
    routines = {
        'GetMAC': ('', 'System.Move(Src^,', 'Byte6[0],4);', 'System.Move(',
                   'Src[4],Byte6[4],', '2);'),
        'SetMAC': ('', 'System.Move(MAC[0],', 'Src^,4);', 'System.Move(',
                   'MAC[4],Src[4],', '2);'),
        'GetIP': ('', 'System.Move(', 'Src^,IP[0],4);'),
        'SetIP': ('', 'System.Move(', 'IP[0],Src^,4);'),
    }
    edits = []
    for name, lines in routines.items():
        routine = source.index(f'Procedure {name}')
        start = source.index('  asm', routine)
        stop = source.index('  end;', start) + len('  end;')
        edits.append(fixed_width_edit(source, start, stop, lines))
    return edits


def goz_window_move_edits(source):
    routine = source.index(GOZ_WINDOW_MOVE_HEADER)
    start = source.index(' begin',routine)
    asm_end = source.index('  end;',start)+len('  end;')
    stop = source.index(' end;',asm_end)+len(' end;')
    lines = (
        'var Words:DWord;',
        'begin',
        'if Size=0 then Exit;',
        'Words:=(Size shr 4) shl 2;',
        'Size:=Size and 15;',
        'while Words<>0 do begin',
        'System.PLongWord(Tgt)^:=',
        'System.PLongWord(Src)^;',
        'Inc(Tgt,4);',
        'Inc(Src,4);',
        'Dec(Words);',
        'end;',
        'while Size<>0 do begin',
        'Tgt^:=Src^;',
        'Inc(Tgt); Inc(Src);',
        'Dec(Size);',
        'end;',
        'end;',
    )
    return [fit_fixed_width_edit(source,start,stop,lines)]


def goz_window_moveex_edits(source):
    header = source.index(GOZ_WINDOW_MOVEEX_HEADER)
    start = source.index(' begin',header)
    asm_end = source.index('  end;',start)+len('  end;')
    stop = source.index(' end;',asm_end)+len(' end;')
    lines = (
        'begin',
        'if Size=0 then Exit; Inc(TgtBase,TgtOfs);',
        'repeat',
        'TgtBase^:=Src^;',
        'Inc(TgtBase);',
        'Inc(Src); Dec(',
        'Size); until',
        'Size=0',
        ';end;',
    )
    return [fit_fixed_width_edit(source,start,stop,lines)]


def goz_window_fillchar_edits(source):
    routine = source.index(GOZ_WINDOW_FILLCHAR_HEADER)
    start = source.index(' begin',routine)
    asm_end = source.index('  end;',start)+len('  end;')
    stop = source.index(' end;',asm_end)+len(' end;')
    lines = (
        'var Groups,Pattern:DWord;',
        'begin',
        'if Size=0 then Exit;',
        'Groups:=Size shr 4;',
        'Size:=Size and 15;',
        'Pattern:=DWord(Value)*$01010101;',
        'if Groups<>0 then repeat',
        'System.PLongWord(Src)^:=Pattern;',
        'System.PLongWord(Src+4)^:=Pattern;',
        'System.PLongWord(Src+8)^:=Pattern;',
        'System.PLongWord(Src+12)^:=Pattern;',
        'Inc(Src,16); Dec(Groups);',
        'until Groups=0;',
        'if Size<>0 then repeat',
        'Src^:=Value;',
        'Inc(Src); Dec(Size);',
        'until Size=0;',
        'end;',
    )
    return [fit_fixed_width_edit(source,start,stop,lines)]


def goz_window_hal_set_edits(source):
    header = source.rindex(GOZ_WINDOW_SET_HEADER)
    start = source.index('  begin',header)
    stop = source.index('Procedure __schedule_barrier();',start)
    expected = ('begin','asm','STR  R1,[R0];','end;','end;')
    assert tuple(line.strip() for line in source[start:stop].splitlines() if line.strip()) == expected
    return [fit_fixed_width_edit(source,start,stop,('begin','PLongWord(Addr)^',':=Value',';end;'))]


def goz_window_hal_byte_access_edits(source):
    """Preserve the native access widths and explicit network byte order."""
    # The inlined System.SwapEndian can evaluate its argument twice. Stage
    # the memory value locally before swapping in both build profiles.
    captured = {
        'EndianWord': ('var V:', 'Word;', 'begin V:=val;', 'val:=SwapEndian', '(V); end;'),
        'EndianDWord': ('var V:', 'DWord; begin', 'V:=val;', 'val:=SwapEndian(', 'V);', 'end;'),
        'GetWord_': ('var V:', 'Word;', 'begin V:=', 'PWord(Src)^;', 'val:=SwapEndian(', 'V);', 'end;'),
        'GetDWord_': ('var V:', 'DWord;begin V:=', 'PLongWord(Src)^', ';val:=SwapEndian(', 'V);', 'end;'),
    }
    routines = {
        'GetByte': ('val:=Src^;',),
        'SetByte': ('Src^:=val;',),
        'SetWord_': ('PWord(Src)^:=', 'SwapEndian(val);'),
        'GetDWord': ('val:=', 'PLongWord(Src)^;'),
        'SetDWord': ('PLongWord(Src)^:=', 'val;'),
        'SetDWord_': ('PLongWord(Src)^', ':=SwapEndian(val)', ';'),
    }
    implementation=source.lower().index('implementation')
    edits=[]
    for name,lines in {**captured,**routines}.items():
        routine=re.compile(r'^Procedure '+name+r'\s*\(',re.I|re.M).search(source,implementation)
        if routine is None:raise ValueError(f'FIX001: HAL procedure {name} was not found')
        start=source.index('  asm',routine.start())
        stop=source.index('  end;',start)+len('  end;')
        if name in captured:
            start=source.index(' begin',routine.start())
            stop=source.index(' end;',stop)+len(' end;')
        edits.append(fit_fixed_width_edit(source,start,stop,lines))
    decimal = 'Output[Len] :=  Char( (val mod 10) + 48);'
    if source.count(decimal,implementation) != 1:
        raise ValueError('FIX001: expected the verified DWordToStr digit assignment')
    start = source.index(decimal,implementation)+decimal.index('Char')
    edits.append((start,start+4,'Byte'))
    return edits


def plan_roket_edf_scale(inputs, sources, edits, applied):
    from .sbit_calls import argument_spans

    fix = 'roket-edf-scale-literals'
    digest = '93bb16a380b097b503042c1fcf154ecc372c2483f9c7bded41406e0d6f23e7c4'
    matches = [(path,source) for path,source in zip(inputs,sources)
               if path.stem.casefold()=='uedfchannelsconfig']
    if len(matches)!=1 or hashlib.sha256(matches[0][0].read_bytes()).hexdigest()!=digest:
        raise ValueError(f'FIX001: {fix} requires original uEDFChannelsConfig.mpas, SHA-256 {digest}')
    path, source = matches[0]
    tokens = [token for token in tokenize(source,str(path)) if token.kind not in ('space','comment')]
    keys = [token.text.casefold() for token in tokens]
    replacements = []
    for index,key in enumerate(keys):
        if key!='edfaddchannel' or keys[index+1:index+2]!=['(']:
            continue
        arguments = argument_spans(keys,index+1)
        if len(arguments)!=5:
            continue
        first,stop = arguments[-1]
        if stop==first+1 and tokens[first].text=="'1000000.0'":
            token = tokens[first]
            replacements.append((token.start,token.end,"'1000000'".ljust(token.end-token.start)))
    if len(replacements)!=11:
        raise ValueError(f'FIX001: {fix} requires 11 verified EDF maximum values')
    edits.setdefault(path,[]).extend(replacements)
    applied.append({'id':fix,'version':1,'stage':'before-preprocess','source':str(path),
                    'sha256':digest,'behavior':'Represent 1000000 in 11 eight-byte EDF numeric fields'})


def plan_fixes(inputs, source_texts, requested, early_edits=None):
    requested = tuple(requested)
    if len(set(requested)) != len(requested):
        raise ValueError('FIX001: Duplicate source fix')
    if set(requested)-set(FIX_NAMES):
        raise ValueError('FIX001: Unknown source fix')
    edits, applied = {}, []
    if SHUTTLE_WITH_FIX in requested:
        applied.append(plan_shuttle_with(inputs,source_texts))
    if SHUTTLE_RAMP_FIX in requested:
        applied.append(plan_shuttle_ramp(inputs,source_texts))
    if SHUTTLE_DISPLAY_FIX in requested:
        applied.append(plan_shuttle_display(inputs,source_texts))
    for fix in (SHUTTLE_CAM_FIX,G2T_CAM_FIX):
        if fix in requested:
            applied.append(plan_shuttle_cam(inputs,source_texts,fix=fix))
    if F767_PREFIX_FIX in requested:
        applied.append(plan_f767_prefix(inputs,source_texts))
    if 'aero15t-real-declarations' in requested:
        from .aero15t_real_declarations import plan as plan_aero_real_declarations
        applied.append(plan_aero_real_declarations(inputs,source_texts))
    if H743_CLOCK_FIX in requested:
        plan_h743_legacy_clock(inputs,source_texts,edits,applied)
    if H743_DOUBLE_FIX in requested:
        plan_h743_legacy_double(inputs,source_texts,edits if early_edits is None else early_edits,applied)
    if H743_DMAMUX_FIX in requested:
        plan_h743_legacy_dmamux(inputs,source_texts,edits if early_edits is None else early_edits,applied)
    if ROKET_BDMA_FIX in requested:
        applied.append(plan_roket_bdma(inputs,source_texts))
    if ROKET_D2_FIX in requested:
        applied.append(plan_roket_d2(inputs,source_texts))
    for buffer_fix in (ROKET_SD_IDMA_FIX, ROKET_EDF_BUFFER_FIX):
        if buffer_fix in requested:
            applied.append(plan_roket_sd_idma(inputs,source_texts,buffer_fix))
    if H743_CONSTREF_FIX in requested:
        plan_h743_constref(inputs,source_texts,edits,applied)
    if 'roket-edf-scale-literals' in requested:
        plan_roket_edf_scale(inputs,source_texts,edits,applied)
    if 'aero15t-real-to-int' in requested:
        from .aero15t_real_to_int import plan as plan_aero_real_to_int
        plan_aero_real_to_int(inputs, source_texts, edits, applied)
    if 'aero15t-coordinate-table' in requested:
        from .aero15t_real_declarations import plan_coordinate_table
        plan_coordinate_table(inputs, source_texts, edits, applied)
    if 'aero15t-timers-init' in requested:
        from .f767_timer_registers import plan_aero_timers_init
        plan_aero_timers_init(inputs, source_texts, edits, applied)
    if 'aero15t-can-cycle' in requested:
        from .aero15t_can_cycle import plan as plan_aero_can_cycle
        plan_aero_can_cycle(inputs, source_texts, edits, applied)
    if F767_POWERGRAPH_FIX in requested:
        applied.append(plan_f767_powergraph(inputs,source_texts))
    if F767_EEPROM_FIX in requested:
        applied.append(plan_f767_eeprom(inputs,source_texts))
    if SHUTTLE_DRIVE_REAL_FIX in requested:
        applied.append(plan_shuttle_drive_real(inputs,source_texts))
    if SHUTTLE_PWM_FIX in requested:
        applied.append(plan_shuttle_pwm(inputs,source_texts))
    for fix in (SHUTTLE_SUPERCYCLE_FIX,G2T_SUPERCYCLE_FIX):
        if fix in requested:
            applied.append(plan_shuttle_supercycle(inputs,source_texts,edits,fix=fix))
    if 'goz-g2t-main-level' in requested:
        from .goz_g2t_levels import plan as plan_g2t_levels
        applied.append(plan_g2t_levels(inputs,source_texts,edits))
    if 'goz-g2t-lidar-startup' in requested:
        from .goz_g2t_lidar_startup import plan as plan_g2t_lidar_startup
        applied.append(plan_g2t_lidar_startup(inputs,source_texts,edits))
    if SHUTTLE_TRACK_STOP_FIX in requested:
        applied.append(plan_shuttle_stop(inputs,source_texts))
    if G2T_WITH_FIX in requested:
        applied.append(plan_g2t_with(inputs,source_texts))
    for fix in (SHUTTLE_LOADPG_FIX, G2T_LOADPG_FIX):
        if fix in requested:
            plan_loadpg(inputs, source_texts, edits, applied, fix=fix)
    if WINDOW_COMPACT_IO_FIX in requested:
        plan_window_io(inputs, source_texts, edits, applied)
    if WINDOW_TCP_CONTROL_FIX in requested:
        plan_window_tcp_control(inputs, source_texts, edits, applied)
    if WINDOW_ENVELOPE_CRC_FIX in requested:
        plan_window_envelope_crc(inputs, source_texts, edits, applied)
    if 'goz-window-input-crc-inline' in requested:
        pinned = []
        for path, source in zip(inputs, source_texts):
            if path.name.casefold()=='ucrc32.mpas':
                raw = path.read_bytes()
                if hashlib.sha256(raw).hexdigest()==GOZ_WINDOW_INPUT_CRC_SHA256 and raw.decode('cp1251')==source:
                    pinned.append((path, source))
        if len(pinned)!=1:
            raise ValueError('FIX001: goz-window-input-crc-inline requires the exact archived GOZ-Window uCRC32 unit')
        path,source = pinned[0]
        call = 'CalcCRC32(stin[i],lCRC32);'
        if source.count(call)!=1:
            raise ValueError('FIX001: goz-window-input-crc-inline expects one local CRC32 byte update')
        start = source.index(call)
        # The pinned callee reads and updates this ordinary DWord. In the generated
        # unit stin is an array of Byte and System.Byte selects the low CRC byte.
        inline = 'lCRC32 := (lCRC32 shr 8) xor Table[stin[i] xor System.Byte(lCRC32)];'
        edits.setdefault(path,[]).append((start,start+len(call),inline))
        applied.append({'id':'goz-window-input-crc-inline','version':1,'stage':'frontend','source':str(path),
                        'sha256':GOZ_WINDOW_INPUT_CRC_SHA256,
                        'behavior':'Inline the unchanged DWord CRC32 byte update without taking its address'})
    if WINDOW_COMMAND_FIX in requested:
        plan_window_commands(inputs, source_texts, edits, applied)
    if WINDOW_STARTUP_FP_FIX in requested:
        plan_window_startup_fp(inputs, source_texts, edits, applied)
    if WINDOW_USART_DIV_FIX in requested:
        plan_window_usart_division(inputs, source_texts, edits, applied)
    from .eth_mmio_f767 import FIX_MODULES as ethernet_profiles, plan as plan_eth_mmio
    for eth_mmio_fix in ethernet_profiles:
        if eth_mmio_fix in requested:
            applied.append(plan_eth_mmio(inputs, source_texts, fix=eth_mmio_fix))
    from .gpio_mmio_f767 import FIX as gpio_mmio_fix, plan as plan_gpio_mmio
    if gpio_mmio_fix in requested:
        applied.append(plan_gpio_mmio(inputs, source_texts))
    if 'crc32-bounds' in requested:
        matches = [(path,text) for path,text in zip(inputs,source_texts)
                   if hashlib.sha256(path.read_bytes()).hexdigest() == CRC_SHA256]
        if len(matches) != 1:
            raise ValueError('FIX001: crc32-bounds requires exactly one unchanged uCRC32 source, SHA-256 '+CRC_SHA256)
        path,source = matches[0]
        if path.read_bytes().decode('cp1251') != source:
            raise ValueError('FIX001: Source changed while planning crc32-bounds')
        tokens = [t for t in tokenize(source,str(path)) if t.kind not in ('space','comment')]
        keys = [t.text.lower() for t in tokens]
        impl = keys.index('implementation')
        routine = next(i for i in range(impl,len(keys)-1)
                       if keys[i:i+2] == ['procedure','calccrc32st'])
        body = next(i for i in range(routine,len(keys)) if keys[i]=='begin')
        loop = next(i for i in range(body,len(keys)) if keys[i]=='for')
        # Only this exact version is eligible; assertions detect mistakes in the recipe.
        assert keys[loop:loop+8] == ['for','i',':=','0','to','count','-','1']
        guard = (' if System.Length(crc32st) < 9 then System.Halt(201);'
                 ' if NeedTestCRC32 and (count > System.Length(stin)) then System.Halt(201); ')
        edits[path] = [(tokens[body].end,tokens[body].end,guard),
                       (tokens[loop].start,tokens[loop].start,'if count <> 0 then ')]
        applied.append({'id':'crc32-bounds','version':1,'source':str(path),'sha256':CRC_SHA256,
                        'behavior':'Empty enabled CRC is 00000000; count cannot exceed input storage; output requires 9 bytes'})
    if 'crc16-word-count' in requested:
        matches=[(path,text) for path,text in zip(inputs,source_texts)
                 if hashlib.sha256(path.read_bytes()).hexdigest()==CRC16_AERO_SHA256]
        if len(matches)!=1:
            raise ValueError('FIX001: crc16-word-count requires exactly one unchanged Aero15t uCRC16 source, SHA-256 '+CRC16_AERO_SHA256)
        path,source=matches[0]
        if path.read_bytes().decode('cp1251')!=source:
            raise ValueError('FIX001: Source changed while planning crc16-word-count')
        tokens=[t for t in tokenize(source,str(path)) if t.kind not in ('space','comment')]
        keys=[t.text.lower() for t in tokens]
        impl=keys.index('implementation')
        routine=next(i for i in range(impl,len(keys)-1) if keys[i:i+2]==['function','crc161'])
        body=next(i for i in range(routine,len(keys)) if keys[i]=='begin')
        counter=next(i for i in range(routine,body) if keys[i:i+4]==['i',':','integer',';'])
        loop=next(i for i in range(body,len(keys)) if keys[i]=='for')
        assert keys[loop:loop+10]==['for','i',':=','0','to','(','size','-','1',')']
        edits[path]=[(tokens[counter+2].start,tokens[counter+2].end,'LongInt'),
                     (tokens[loop].start,tokens[loop].start,'if size <> 0 then '),
                     (tokens[loop+6].start,tokens[loop+6].start,'LongInt('),
                     (tokens[loop+6].end,tokens[loop+6].end,')')]
        applied.append({'id':'crc16-word-count','version':1,'source':str(path),'sha256':CRC16_AERO_SHA256,
                        'behavior':'crc161 uses a signed 32-bit loop counter, widens size before subtracting 1 and skips an empty input; Word counts above 32768 are processed. Caller must supply a valid readable buffer.'})
    if 'goz-systick-reload' in requested:
        matches = [(path, text) for path, text in zip(inputs, source_texts)
                   if hashlib.sha256(path.read_bytes()).hexdigest() == GOZ_TIMING_SHA256]
        if len(matches) != 1:
            raise ValueError('FIX001: goz-systick-reload requires exactly one unchanged GozStend uTiming source, SHA-256 '
                             + GOZ_TIMING_SHA256)
        path, source = matches[0]
        if path.read_bytes().decode('cp1251') != source:
            raise ValueError('FIX001: Source changed while planning goz-systick-reload')
        before, after = 'STK_LOAD:=0xFFFFFFFF;', 'STK_LOAD:=0x00FFFFFF;'
        assert source.count(before) == 1 and len(before) == len(after)
        start = source.index(before)
        edits[path] = [(start, start+len(before), after)]
        applied.append({'id': 'goz-systick-reload', 'version': 1, 'source': str(path), 'sha256': GOZ_TIMING_SHA256,
                        'stage': 'before-preprocess', 'behavior': 'Use the maximum 24-bit SysTick reload value in InitMainTimer'})
    if 'goz-adxl-hardware-i2c' in requested:
        matches = [(path, text) for path, text in zip(inputs, source_texts)
                   if hashlib.sha256(path.read_bytes()).hexdigest() == GOZ_ADXL_SHA256]
        if len(matches) != 1:
            raise ValueError('FIX001: goz-adxl-hardware-i2c requires exactly one unchanged GozStend uADXL345401 source, SHA-256 '
                             + GOZ_ADXL_SHA256)
        path, source = matches[0]
        if path.read_bytes().decode('cp1251') != source:
            raise ValueError('FIX001: Source changed while planning goz-adxl-hardware-i2c')
        edits[path] = goz_adxl_edits(source)
        applied.append({'id': 'goz-adxl-hardware-i2c', 'version': 1, 'source': str(path), 'sha256': GOZ_ADXL_SHA256,
                        'stage': 'before-preprocess',
                        'behavior': 'Write the ADXL345 configuration through the F401 I2C1 polling driver; Halt(211) on error'})
    if ADXL_GPIO_FIX in requested:
        plan_adxl_direct_gpio(inputs, source_texts, applied)
    if 'goz-uart-startup' in requested:
        matches = [(path, text) for path, text in zip(inputs, source_texts)
                   if hashlib.sha256(path.read_bytes()).hexdigest() == GOZ_MAIN_SHA256]
        if len(matches) != 1:
            raise ValueError('FIX001: goz-uart-startup requires exactly one unchanged GozStend F401 source, SHA-256 '
                             + GOZ_MAIN_SHA256)
        path, source = matches[0]
        if path.read_bytes().decode('cp1251') != source:
            raise ValueError('FIX001: Source changed while planning goz-uart-startup')
        edits[path] = goz_uart_startup_edits(source)
        applied.append({'id': 'goz-uart-startup', 'version': 1, 'source': str(path), 'sha256': GOZ_MAIN_SHA256,
                        'stage': 'before-preprocess',
                        'behavior': 'Initialize USART1 and DMA2 before the first RecBufToBuffer transmission'})
    if 'goz-real32' in requested:
        plan_goz_real32(inputs, source_texts, edits, applied)
    if 'goz-share-pwm-cases' in requested and 'goz-share-pwm-scales' not in requested:
        matches = [(path, source) for path, source in zip(inputs, source_texts)
                   if hashlib.sha256(path.read_bytes()).hexdigest() == GOZ_TIM3_PWM_SHA256]
        if len(matches) != 1:
            raise ValueError('FIX001: goz-share-pwm-cases requires the unchanged GozStend uTim3DMA401 source, SHA-256 '
                             + GOZ_TIM3_PWM_SHA256)
        path, source = matches[0]
        if path.read_bytes().decode('cp1251') != source:
            raise ValueError('FIX001: Source changed while planning goz-share-pwm-cases')
        edits[path] = goz_share_pwm_cases_edits(source)
        applied.append({'id': 'goz-share-pwm-cases', 'version': 1, 'source': str(path),
                        'sha256': GOZ_TIM3_PWM_SHA256, 'stage': 'before-preprocess',
                        'behavior': 'Use one shared SetPWMTimer body for the six identical PWM CASE arms'})
    if HX711_SIGN_FIX in requested:
        plan_hx711_sign(inputs, source_texts, applied)
    if 'goz-clear-tim3-buffers' in requested:
        matches = [(path, source) for path, source in zip(inputs, source_texts)
                   if hashlib.sha256(path.read_bytes()).hexdigest() == GOZ_TIM3_PWM_SHA256]
        if len(matches) != 1:
            raise ValueError('FIX001: goz-clear-tim3-buffers requires the unchanged GozStend uTim3DMA401 source, SHA-256 '
                             + GOZ_TIM3_PWM_SHA256)
        path, source = matches[0]
        if path.read_bytes().decode('cp1251') != source:
            raise ValueError('FIX001: Source changed while planning goz-clear-tim3-buffers')
        edits.setdefault(path, []).extend(goz_clear_tim3_buffers_edits(source))
        applied.append({'id': 'goz-clear-tim3-buffers', 'version': 1, 'source': str(path),
                        'sha256': GOZ_TIM3_PWM_SHA256, 'stage': 'before-preprocess',
                        'behavior': 'Use a shared halfword clear loop for the four DMA buffers before peripheral setup'})
    if 'goz-share-timer-mode-setup' in requested:
        matches = [(path, source) for path, source in zip(inputs, source_texts)
                   if hashlib.sha256(path.read_bytes()).hexdigest() == GOZ_TIM3_PWM_SHA256]
        if len(matches) != 1:
            raise ValueError('FIX001: goz-share-timer-mode-setup requires the unchanged GozStend uTim3DMA401 source, '
                             'SHA-256 ' + GOZ_TIM3_PWM_SHA256)
        path, source = matches[0]
        if path.read_bytes().decode('cp1251') != source:
            raise ValueError('FIX001: Source changed while planning goz-share-timer-mode-setup')
        edits.setdefault(path, []).extend(goz_share_timer_mode_setup_edits(source))
        applied.append({'id': 'goz-share-timer-mode-setup', 'version': 1, 'source': str(path),
                        'sha256': GOZ_TIM3_PWM_SHA256, 'stage': 'before-preprocess',
                        'behavior': 'Use shared TIM3/DMA writes with exact mode values and preserve their order'})
    if 'goz-share-pwm-scales' in requested:
        matches = [(path, source) for path, source in zip(inputs, source_texts)
                   if hashlib.sha256(path.read_bytes()).hexdigest() == GOZ_TIM3_PWM_SHA256]
        if len(matches) != 1:
            raise ValueError('FIX001: goz-share-pwm-scales requires the unchanged GozStend uTim3DMA401 source, '
                             'SHA-256 ' + GOZ_TIM3_PWM_SHA256)
        path, source = matches[0]
        if path.read_bytes().decode('cp1251') != source:
            raise ValueError('FIX001: Source changed while planning goz-share-pwm-scales')
        edits.setdefault(path, []).extend(goz_share_pwm_scales_edits(source))
        applied.append({'id': 'goz-share-pwm-scales', 'version': 3, 'source': str(path),
                        'sha256': GOZ_TIM3_PWM_SHA256, 'stage': 'before-preprocess',
                        'supersedes': 'goz-share-pwm-cases',
                        'behavior': 'Use one compare update with bounded integer scales and preserve DShot commands'})
    if 'goz-compact-dshot' in requested:
        matches = [(path, source) for path, source in zip(inputs, source_texts)
                   if hashlib.sha256(path.read_bytes()).hexdigest() == GOZ_TIM3_PWM_SHA256]
        if len(matches) != 1:
            raise ValueError('FIX001: goz-compact-dshot requires the unchanged GozStend uTim3DMA401 source, '
                             'SHA-256 ' + GOZ_TIM3_PWM_SHA256)
        path, source = matches[0]
        if path.read_bytes().decode('cp1251') != source:
            raise ValueError('FIX001: Source changed while planning goz-compact-dshot')
        edits.setdefault(path, []).extend(goz_compact_dshot_edits(source))
        applied.append({'id': 'goz-compact-dshot', 'version': 1, 'source': str(path),
                        'sha256': GOZ_TIM3_PWM_SHA256, 'stage': 'before-preprocess',
                        'behavior': 'Pack all 16 DShot bits into one local word and preserve 16 ordered pulse stores'})
    if 'goz-pack-telemetry' in requested:
        matches = [(path, source) for path, source in zip(inputs, source_texts)
                   if hashlib.sha256(path.read_bytes()).hexdigest() == GOZ_TELEMETRY_SHA256]
        if len(matches) != 1:
            raise ValueError('FIX001: goz-pack-telemetry requires the unchanged GozStend Dev1585 source, SHA-256 '
                             + GOZ_TELEMETRY_SHA256)
        path, source = matches[0]
        if path.read_bytes().decode('cp1251') != source:
            raise ValueError('FIX001: Source changed while planning goz-pack-telemetry')
        edits[path] = goz_pack_telemetry_edits(source)
        applied.append({'id': 'goz-pack-telemetry', 'version': 1, 'source': str(path),
                        'sha256': GOZ_TELEMETRY_SHA256, 'stage': 'before-preprocess',
                        'behavior': 'Pack four contiguous record spans, skipping the three alignment gaps'})
    if 'goz-share-mode-reply' in requested:
        matches = [(path, source) for path, source in zip(inputs, source_texts)
                   if hashlib.sha256(path.read_bytes()).hexdigest() == GOZ_TELEMETRY_SHA256]
        if len(matches) != 1:
            raise ValueError('FIX001: goz-share-mode-reply requires the unchanged GozStend Dev1585 source, SHA-256 '
                             + GOZ_TELEMETRY_SHA256)
        path, source = matches[0]
        if path.read_bytes().decode('cp1251') != source:
            raise ValueError('FIX001: Source changed while planning goz-share-mode-reply')
        edits.setdefault(path, []).extend(goz_share_mode_reply_edits(source))
        applied.append({'id': 'goz-share-mode-reply', 'version': 1, 'source': str(path),
                        'sha256': GOZ_TELEMETRY_SHA256, 'stage': 'before-preprocess',
                        'behavior': 'Use one shared send for supported modes; keep the text and timer update'})
    greeting_fixes = {'goz-share-greeting', 'goz-codex-greeting'}.intersection(requested)
    if greeting_fixes:
        matches = [(path, source) for path, source in zip(inputs, source_texts)
                   if hashlib.sha256(path.read_bytes()).hexdigest() == GOZ_TELEMETRY_SHA256]
        if len(matches) != 1:
            raise ValueError(f'FIX001: {", ".join(sorted(greeting_fixes))} requires the unchanged '
                             f'GozStend Dev1585 source, SHA-256 {GOZ_TELEMETRY_SHA256}')
        path, source = matches[0]
        if path.read_bytes().decode('cp1251') != source:
            raise ValueError('FIX001: Source changed while planning the GozStend greeting')
        metadata = {'version': 1, 'source': str(path), 'sha256': GOZ_TELEMETRY_SHA256,
                    'stage': 'before-preprocess'}
        if 'goz-codex-greeting' in greeting_fixes:
            marker = "  cInit4 : string[73] = 'CB protocol: 1'+#$0D+#$0A"
            lines = [line for line in source.splitlines() if line.startswith(marker)]
            if len(lines) != 1:
                raise ValueError('FIX001: goz-codex-greeting requires the verified cInit4 initializer')
            start = source.index(lines[0])
            updated = marker + "+'Firmware built with ARM Pascal by Codex'+#$0D+#$0A;"
            edit = fixed_width_edit(source, start, start + len(lines[0]), (updated,))
            edits.setdefault(path, []).append(edit)
            source = source[:edit[0]] + edit[2] + source[edit[1]:]
            applied.append(dict(metadata, id='goz-codex-greeting',
                                behavior='Replace the cInit4 attribution and remove the phone line'))
        if 'goz-share-greeting' in greeting_fixes:
            edits.setdefault(path, []).extend(goz_share_greeting_edits(source))
            applied.append(dict(metadata, id='goz-share-greeting',
                                behavior='Use one send site with exact Flash string lengths and retain six delays'))
    if 'goz-direct-command-bytes' in requested:
        expected = (GOZ_TELEMETRY_SHA256, GOZ_TIM3_PWM_SHA256)
        originals = {}
        for path, source in zip(inputs, source_texts):
            raw = path.read_bytes()
            digest = hashlib.sha256(raw).hexdigest()
            if digest not in expected:
                continue
            if digest in originals or raw.decode('cp1251') != source:
                raise ValueError(f'FIX001: Duplicate or changed source for goz-direct-command-bytes: {path}')
            originals[digest] = path, source
        if originals.keys() != set(expected):
            raise ValueError('FIX001: goz-direct-command-bytes requires unchanged GozStend Dev1585 and uTim3DMA401 '
                             + 'sources, SHA-256 ' + ', '.join(expected))
        path, source = originals[GOZ_TELEMETRY_SHA256]
        edits.setdefault(path, []).extend(goz_direct_command_bytes_edits(source))
        applied.append({'id': 'goz-direct-command-bytes', 'version': 1, 'source': str(path),
                        'sha256': GOZ_TELEMETRY_SHA256, 'stage': 'before-preprocess',
                        'requirements': {str(originals[GOZ_TIM3_PWM_SHA256][0]): GOZ_TIM3_PWM_SHA256},
                        'behavior': 'Preserve the 12 native byte stores to verified command destinations'})
    ethernet_fixes = [name for name in ('goz-window-ether-addresses', 'ether-address-copies') if name in requested]
    if len(ethernet_fixes) > 1:
        raise ValueError('FIX001: Select only one Ethernet address copy fix')
    if ethernet_fixes:
        fix = ethernet_fixes[0]
        accepted = (GOZ_WINDOW_ETH_SHA256,) if fix == 'goz-window-ether-addresses' else ETH_ADDRESS_SOURCES
        matches = []
        for path, source in zip(inputs, source_texts):
            raw = path.read_bytes()
            digest = hashlib.sha256(raw).hexdigest()
            if digest not in accepted:
                continue
            if raw.decode('cp1251') != source:
                raise ValueError(f'FIX001: Source changed while planning {fix}')
            matches.append((path, source, digest))
        if len(matches) != 1:
            raise ValueError(f'FIX001: {fix} requires exactly one verified Drv_Ethernet source, SHA-256 '
                             + ', '.join(accepted))
        path, source, digest = matches[0]
        edits.setdefault(path, []).extend(ether_address_edits(source))
        applied.append({'id': fix, 'version': 1, 'source': str(path),
                        'sha256': digest, 'stage': 'before-preprocess',
                        'behavior': 'Copy four-byte IPv4 and four-plus-two-byte MAC addresses in the native order'})
    hal_fixes = (
        ('goz-window-move',goz_window_move_edits,
         'Return at zero length and preserve forward word and byte copies for positive lengths'),
        ('goz-window-moveex',goz_window_moveex_edits,
         'Use the legacy offset and forward byte copies, returning before access at zero length'),
        ('goz-window-hal-byte-access',goz_window_hal_byte_access_edits,
         'Keep the native byte, halfword and word accesses and explicit big-endian conversions'),
        ('goz-window-fillchar',goz_window_fillchar_edits,
         'Return at zero length and preserve forward word and byte fills for positive lengths'),
        ('goz-window-hal-set',goz_window_hal_set_edits,
         'Use one 32-bit store to the address passed in the original HAL signature'),
        ('goz-window-dwt',None,
         'Use three verified 32-bit F767ZI core register references with CSE disabled in this HAL'),
        ('goz-window-scb-cache-sfr',None,
         'Use direction-checked F767ZI cache registers and preserve the selector bit update'),
        ('goz-window-delay-cycle',None,
         'Use the verified unsigned Thumb counter and one NOP per legacy delay iteration'),
        ('goz-window-sqrt-f4',None,
         'Use the hardware binary32 square root and preserve the caller FPSCR'),
    )
    selected_hal_fixes=[item for item in hal_fixes if item[0] in requested]
    if selected_hal_fixes:
        matches = [(path,source) for path,source in zip(inputs,source_texts)
                   if hashlib.sha256(path.read_bytes()).hexdigest()==GOZ_WINDOW_HAL_SHA256]
        selected_names=', '.join(name for name,_,_ in selected_hal_fixes)
        if len(matches)!=1:
            raise ValueError(f'FIX001: {selected_names} requires the unchanged HAL_STM32F7xx source, SHA-256 '
                             +GOZ_WINDOW_HAL_SHA256)
        path,source = matches[0]
        if path.read_bytes().decode('cp1251')!=source:
            raise ValueError(f'FIX001: Source changed while planning {selected_names}')
        for name,edit,behavior in selected_hal_fixes:
            if edit is not None:
                edits.setdefault(path,[]).extend(edit(source))
            applied.append({'id':name,'version':1,'source':str(path),'sha256':GOZ_WINDOW_HAL_SHA256,
                            'stage':'frontend' if edit is None else 'before-preprocess','behavior':behavior})
    for modbus_fix in (WINDOW_MODBUS_FIX,AERO_MODBUS_FIX):
        if modbus_fix in requested:
            plan_modbus_counts(modbus_fix,inputs,source_texts,edits,applied)
    if 'goz-shuttle-uart2-sfr' in requested:
        from .goz_window_device_sfr import plan_shuttle
        applied.append(plan_shuttle(inputs, source_texts))
    if 'goz-g2t-geometry-real' in requested:
        from .goz_g2t_geometry import plan
        plan(inputs,source_texts,edits,applied)
    if 'goz-g2t-hash-track' in requested:
        from .goz_g2t_hash_track import plan
        applied.append(plan(inputs,source_texts,edits))
    if 'goz-g2t-monitor-display' in requested:
        from .goz_g2t_display import plan
        applied.append(plan(inputs,source_texts))
    if 'goz-g2t-drive-odometry' in requested:
        from .goz_g2t_drive_odometry import plan
        applied.append(plan(inputs,source_texts))
    if 'goz-g2t-indexed-word-bytes' in requested:
        from .goz_g2t_can_drive import plan
        applied.append(plan(inputs,source_texts))
    if 'aero15t-uart5-sfr' in requested:
        from .goz_window_device_sfr import plan_aero_uart5
        applied.append(plan_aero_uart5(inputs, source_texts))
    if 'aero15t-usart2-sfr' in requested:
        from .goz_window_device_sfr import plan_aero_usart2
        applied.append(plan_aero_usart2(inputs, source_texts))
    if 'goz-g2t-serial-sfr' in requested:
        from .goz_window_device_sfr import plan_g2t
        applied.append(plan_g2t(inputs, source_texts))
    if 'aero15t-crc-sfr' in requested:
        from .goz_window_device_sfr import plan_aero_crc
        applied.append(plan_aero_crc(inputs, source_texts))
    if 'aero15t-spi-dma' in requested:
        from .f767_spi_dma import plan as plan_aero_spi_dma
        applied.append(plan_aero_spi_dma(inputs, source_texts))
    if 'goz-window-device-sfr' in requested:
        from .goz_window_device_sfr import plan
        applied.append(plan(inputs, source_texts))
    streaming_checksum = WINDOW_INTERNET_CHECKSUM_FIX in requested
    if streaming_checksum and 'goz-window-ether-casts' not in requested:
        raise ValueError(f'FIX001: {WINDOW_INTERNET_CHECKSUM_FIX} requires goz-window-ether-casts')
    if F767_WINDOWS_IP_FIX in requested and F767_ETHER_CAST_FIX not in requested:
        raise ValueError(f'FIX001: {F767_WINDOWS_IP_FIX} requires {F767_ETHER_CAST_FIX}')
    if F767_ETHER_CAST_FIX in requested:
        if 'goz-window-ether-casts' in requested:
            raise ValueError(f'FIX001: {F767_ETHER_CAST_FIX} duplicates the GOZ-Window Ethernet HAL option')
        from .goz_window_ether_casts import plan_shared, plan_driver_checksum
        cast_fix=plan_shared(inputs,source_texts)
        applied.append(cast_fix)
        driver, = (path for path in cast_fix['requirements'] if path.lower().endswith('drv_ethernet.mpas'))
        plan_driver_checksum(inputs,source_texts,driver,edits,applied,fix=F767_ETHER_CAST_FIX)
        if F767_WINDOWS_IP_FIX in requested:
            from .goz_window_ether_casts import plan_windows_ip
            applied.append(plan_windows_ip(cast_fix,inputs,source_texts,edits))
    if 'goz-window-ether-casts' in requested:
        from .goz_window_ether_casts import plan, plan_driver_checksum
        cast_fix = plan(inputs, source_texts)
        applied.append(cast_fix)
        driver, = (path for path in cast_fix['requirements'] if path.lower().endswith('drv_ethernet.mpas'))
        plan_driver_checksum(inputs, source_texts, driver, edits, applied, streaming=streaming_checksum)
    if 'goz-window-ether-constants' in requested:
        from .goz_window_ether_constants import plan
        applied.append(plan(inputs, source_texts))
    if 'goz-window-hal-dac-scb' in requested:
        from .goz_window_hal_dac_scb import plan
        applied.append(plan(inputs, source_texts))
    if 'goz-window-hal-word-pointers' in requested:
        from .goz_window_hal_word_pointers import plan
        applied.append(plan(inputs, source_texts))
    if 'goz-window-hal-rcc' in requested:
        from .goz_window_hal_rcc import plan
        applied.append(plan(inputs, source_texts))
    if 'goz-window-hal-scalar-constants' in requested:
        from .goz_window_hal_scalar_constants import plan
        applied.append(plan(inputs, source_texts))
    for fix in ('goz-window-compile-with','goz-shuttle-compile-with','goz-g2t-compile-with','aero15t-compile-with'):
        if fix in requested:
            from .goz_window_compile_with import plan
            applied.append(plan(inputs,source_texts,fix=fix))
    for fix in ('goz-window-strtofloat','goz-shuttle-strtofloat','goz-g2t-strtofloat','aero15t-strtofloat'):
        if fix in requested:
            from .goz_window_strtofloat import plan
            applied.append(plan(inputs,source_texts,fix=fix))
    for fix in ('goz-window-vector-real','goz-shuttle-vector-real','goz-g2t-vector-real','aero15t-vector-real'):
        if fix in requested:
            from .goz_window_vector_real import plan
            applied.append(plan(inputs,source_texts,fix=fix))
    from .goz_window_legacy_math import FIXES as LEGACY_MATH_FIXES, plan as plan_legacy_math
    for fix in LEGACY_MATH_FIXES:
        if fix in requested:
            plan_legacy_math(fix, inputs, source_texts, edits, applied)
    for fix in ('goz-window-uart5-rx','goz-g2t-uart5-rx','aero15t-uart5-rx'):
        if fix in requested:
            from .goz_window_uart5_rx import plan
            applied.append(plan(inputs,source_texts,fix=fix))
    for fix in (SHUTTLE_TRIG_FIX, G2T_TRIG_FIX):
        if fix in requested:
            plan_legacy_trig(inputs, source_texts, edits, applied, fix=fix)
    if 'servo-flash-addresses' in requested:
        matches = [(path, source) for path, source in zip(inputs, source_texts)
                   if hashlib.sha256(path.read_bytes()).hexdigest() == SERVO_FLASH_SHA256]
        if len(matches) != 1:
            raise ValueError('FIX001: servo-flash-addresses requires the unchanged ServoEEPROM uFlash source, SHA-256 '
                             + SERVO_FLASH_SHA256)
        path, source = matches[0]
        if path.read_bytes().decode('cp1251') != source:
            raise ValueError('FIX001: Source changed while planning servo-flash-addresses')
        addresses = (
            ('memcpy(@Rec, Address, FLASH_RECORD_SIZE);', 'Address', 'System.Pointer'),
            ('dst := Address;', 'Address', 'System.PLongWord'),
            ('p := RecordAddress(i);', 'RecordAddress(i)', 'System.PLongWord'),
        )
        edits[path] = []
        for context, address, pointer_type in addresses:
            assert source.count(context) == 1, context
            start = source.index(context) + context.index(address)
            edits[path].append((start, start + len(address), f'{pointer_type}({address})'))
        applied.append({'id': 'servo-flash-addresses', 'version': 1, 'source': str(path),
                        'sha256': SERVO_FLASH_SHA256,
                        'behavior': 'Preserve the three DWord address uses in the native ServoEEPROM listing'})
    return edits, applied


def prepare_fixed_sources(inputs, source_texts, requested):
    early_edits = {}
    edits, applied = plan_fixes(inputs, source_texts, requested, early_edits)
    early = {row['source'] for row in applied
             if row.get('stage') == 'before-preprocess' and row['id'] not in (HX711_SIGN_FIX,H743_DOUBLE_FIX,H743_DMAMUX_FIX)}
    hx711_source = next((row['source'] for row in applied if row['id'] == HX711_SIGN_FIX), None)
    prepared = []
    for path, text in zip(inputs, source_texts):
        replacements = early_edits.get(path, [])
        if str(path) in early:
            replacements += edits.pop(path)
        for start, end, replacement in replacements:
            # Early replacements must preserve diagnostic positions.
            assert end - start == len(replacement)
            text = text[:start] + replacement + text[end:]
        if str(path) == hx711_source:
            # Keep non-length-preserving goz-real32 edits for the frontend.
            text = apply_hx711_sign(text)
        prepared.append(text)
    return prepared, edits, applied
