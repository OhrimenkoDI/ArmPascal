"""Clock planning for the native H743 LCD example and its editor dialog."""
from decimal import Decimal
from fractions import Fraction

DEFAULT = {
    'source': 'hse', 'hseMHz': '25', 'pllM': 5, 'pllN': 160,
    'pllP': 2, 'pllQ': 4, 'pllR': 4, 'cpuDivider': 1, 'ahbDivider': 2,
    'apb1Divider': 2, 'apb2Divider': 2, 'apb3Divider': 2, 'apb4Divider': 2,
}
AHB = {1: 0, 2: 8, 4: 9, 8: 10, 16: 11, 64: 12, 128: 13, 256: 14, 512: 15}
APB = {1: 0, 2: 4, 4: 5, 8: 6, 16: 7}
SOURCE = {'hse': 2, 'hse-bypass': 2, 'hsi': 0}
OSCILLATOR = {'hse': 'RCC_HSE_ON', 'hse-bypass': 'RCC_HSE_BYPASS', 'hsi': '0'}


def plan(overrides=None):
    if overrides is not None and (not isinstance(overrides, dict) or set(overrides) - DEFAULT.keys()):
        raise ValueError('Unknown H743 clock settings.')
    options = dict(DEFAULT, **(overrides or {}))
    source = options['source']
    if not isinstance(source, str) or source not in SOURCE:
        raise ValueError('Select HSE crystal, HSE bypass, or HSI.')
    try:
        mhz = Decimal(str(options['hseMHz']))
        if not mhz.is_finite() or not 4 <= mhz <= 48:
            raise ValueError
        hertz = mhz * 1_000_000
        if hertz != hertz.to_integral_value():
            raise ValueError
    except (ArithmeticError, ValueError):
        raise ValueError('Set HSE in MHz from 4 to 48, with up to 6 decimal places.') from None
    options['hseMHz'] = format(mhz.normalize(), 'f')
    input_hz = 64_000_000 if source == 'hsi' else int(hertz)
    m, n, p, q, r = (options['pll'+name] for name in 'MNPQR')
    if any(type(value) is not int for value in (m, n, p, q, r)) or not (
            1 <= m <= 63 and 4 <= n <= 512 and 2 <= p <= 128 and p % 2 == 0
            and 1 <= q <= 128 and 1 <= r <= 128):
        raise ValueError('PLL1 factors must be integers. PLL1 P must be even (2–128).')
    dividers = [options[key] for key in ('cpuDivider', 'ahbDivider',
                'apb1Divider', 'apb2Divider', 'apb3Divider', 'apb4Divider')]
    if any(type(value) is not int or value not in allowed
           for value, allowed in zip(dividers, (AHB, AHB, APB, APB, APB, APB))):
        raise ValueError('Select a supported CPU, AHB or APB prescaler.')
    cpu_div, ahb_div, apb1_div, apb2_div, apb3_div, apb4_div = dividers
    ref = Fraction(input_hz, m)
    if not 2_000_000 <= ref <= 16_000_000:
        raise ValueError('H743 PLL1 wide VCO needs an input from 2 to 16 MHz after M.')
    vco = ref * n
    if not 192_000_000 <= vco <= 836_000_000:
        raise ValueError('PLL1 VCO must be 192–836 MHz.')
    vci = 1 if ref < 4_000_000 else 2 if ref < 8_000_000 else 3
    sysclk = vco / p
    cpu = sysclk / cpu_div
    ahb = cpu / ahb_div
    apb = [ahb / value for value in dividers[2:]]
    rates = (sysclk, cpu, ahb, *apb)
    if any(rate.denominator != 1 for rate in rates):
        raise ValueError('Choose factors giving whole Hz for the system and bus clocks.')
    if sysclk > 400_000_000 or cpu > 400_000_000 or ahb > 200_000_000 or max(apb) > 100_000_000:
        raise ValueError('VOS1 limits are SYSCLK/CPU 400 MHz, AHB 200 MHz and APB 100 MHz.')
    if cpu < 1_000_000:
        raise ValueError('CPU must be at least 1 MHz for the LCD test timebase.')
    plan_values = {
        'clockSource': SOURCE[source], 'clockOscillator': OSCILLATOR[source],
        'clockInputHz': input_hz, 'clockPLL1M': m, 'clockPLL1N': n,
        'clockPLL1P': p, 'clockPLL1Q': q, 'clockPLL1R': r, 'clockPLL1Range': vci << 2,
        'clockCpuDivider': AHB[cpu_div] << 8, 'clockAhbDivider': AHB[ahb_div],
        'clockApb1Divider': APB[apb1_div] << 4, 'clockApb2Divider': APB[apb2_div] << 8,
        'clockApb3Divider': APB[apb3_div] << 4, 'clockApb4Divider': APB[apb4_div] << 4,
        'clockCpuHz': int(cpu), 'clockAhbHz': int(ahb),
    }
    return options, plan_values, rates


def write_unit(output, options, panel, use_lse=True):
    _, constants, _ = plan(options)
    lines = ['unit lcd_build_config;', '{$mode objfpc}{$H-}', 'interface',
             'uses stm32h7xx_hal_rcc, stm32h7xx_hal_clock_tree;', 'const']
    lines.extend(f'  {key} = {value};' for key, value in constants.items())
    lines.extend([f'  LCDPanel = {panel};', f'  LCDUseLSE = {use_lse};', 'implementation', 'end.', ''])
    (output/'lcd_build_config.pas').write_bytes('\r\n'.join(lines).encode('ascii'))
