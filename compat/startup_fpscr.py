"""Select the measured hardware FPSCR startup flags for a verified project."""

LEGACY_FPSCR_SET_BITS = 0x00C00000
MEASURED_LAYOUTS = ('goz-g2t','goz-shuttle')


def startup_fpscr_bits(target, fpu, layout, *, legacy_fpscr=False, goz_g2t_legacy_fpscr=False):
    if not (legacy_fpscr or goz_g2t_legacy_fpscr):
        return 0
    if legacy_fpscr and not goz_g2t_legacy_fpscr and target in ('STM32H743VI','STM32H723ZG'):
        if fpu != 'VFPV3_D16' or layout is not None:
            raise ValueError('FP001: --legacy-fpscr on STM32H7 requires hardware FPU and the default RAM layout')
        return LEGACY_FPSCR_SET_BITS
    if goz_g2t_legacy_fpscr:
        option = '--goz-g2t-legacy-fpscr'
        layouts = ('goz-g2t',)
    else:
        option = '--legacy-fpscr'
        layouts = MEASURED_LAYOUTS
    if target!='STM32F767ZI' or fpu!='VFPV3_D16' or layout not in layouts:
        raise ValueError(f'FP001: {option} requires STM32F767ZI hardware FPU and --dtcm-layout '
                         + ' or '.join(layouts))
    return LEGACY_FPSCR_SET_BITS
