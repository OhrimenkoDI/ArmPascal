"""Explicit core-only memory/ABI profiles. Peripheral support is a separate layer."""
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Target:
    name: str
    cpu: str
    arch: str
    unit: str
    flash_bytes: int
    ram_base: int
    ram_bytes: int
    irqs: int
    ram_region: str
    flash_base: int = 0x08000000
    fpu: str = 'SOFT'
    hardware_fpu: str = 'SOFT'
    reserved_irqs: tuple[int, ...] = ()
    fpc_device: str | None = None

    @property
    def linker_device(self):
        return self.fpc_device or self.name

    @property
    def stack_top(self):
        return self.ram_base + self.ram_bytes

    @property
    def vector_bytes(self):
        return (16 + self.irqs)*4

    def report(self):
        return dict(asdict(self), peripheralSupport='not implied', hardwareTested=False)


TARGETS = {t.name:t for t in [
    Target('STM32G030F6','cortex-m0plus','ARMV6M','STM32G030',0x8000,0x20000000,0x2000,32,'SRAM'),
    Target('STM32G031F8','cortex-m0plus','ARMV6M','STM32G030',0x10000,0x20000000,0x2000,32,
           'SRAM', reserved_irqs=(7,19,29,30), fpc_device='STM32G030F6'),
    Target('STM32C011F6','cortex-m0plus','ARMV6M','STM32G030',0x8000,0x20000000,0x1800,32,
           'SRAM', reserved_irqs=(0,7,14,16,17,19,23,25,28,29,30), fpc_device='STM32G030F6'),
    Target('STM32F103RB','cortex-m3','ARMV7M','STM32F10X_MD',0x20000,0x20000000,0x5000,43,
           'SRAM',fpc_device='STM32F103XB'),
    Target('STM32F401CC','cortex-m4','ARMV7EM','STM32F401XX',0x40000,0x20000000,0x10000,85,'SRAM',hardware_fpu='FPV4_S16'),
    Target('STM32F401RC','cortex-m4','ARMV7EM','STM32F401XX',0x40000,0x20000000,0x10000,85,'SRAM',hardware_fpu='FPV4_S16'),
    Target('STM32F401RE','cortex-m4','ARMV7EM','STM32F401XX',0x80000,0x20000000,0x18000,85,'SRAM',hardware_fpu='FPV4_S16'),
    Target('STM32F405RG','cortex-m4','ARMV7EM','STM32F405',0x100000,0x20000000,0x20000,82,
           'SRAM1 + SRAM2; CCM excluded',hardware_fpu='FPV4_S16',reserved_irqs=(61,62,78,79)),
    Target('STM32F407VG','cortex-m4','ARMV7EM','STM32F407XX',0x100000,0x20000000,0x20000,82,
           'SRAM1 + SRAM2; CCM excluded',hardware_fpu='FPV4_S16',reserved_irqs=(79,)),
    Target('STM32F767ZI','cortex-m7','ARMV7EM','STM32F767',0x200000,0x20020000,0x60000,110,'SRAM1 + SRAM2; DTCM excluded',hardware_fpu='VFPV3_D16'),
    Target('STM32H743VI','cortex-m7','ARMV7EM','STM32H743',0x200000,0x24000000,0x80000,150,
           'AXI SRAM; optional D2/D3 sections',hardware_fpu='VFPV3_D16',
           reserved_irqs=(42,64,65,66,67,79,123,126,143,147,148)),
    Target('STM32H750VB','cortex-m7','ARMV7EM','STM32H743',0x20000,0x24000000,0x80000,150,
           'AXI SRAM; optional D2/D3 sections',hardware_fpu='VFPV3_D16', fpc_device='STM32H743VI',
           reserved_irqs=(42,64,65,66,67,79,123,126,143,147,148)),
    Target('STM32H723ZG','cortex-m7','ARMV7EM','STM32H723',0x100000,0x24000000,0x20000,163,
           'Unshared AXI SRAM1',hardware_fpu='VFPV3_D16',
           reserved_irqs=(42,64,65,66,67,79,91,98,99,100,101,103,104,105,106,107,
                          108,109,114,121,123,126,143,148,151,152)),
]}


def get_target(name):
    try:
        return TARGETS[name.upper()]
    except (KeyError, AttributeError):
        raise ValueError('TARGET001: Unsupported target '+str(name)) from None


def select_fpu(target, requested, directives):
    allowed = {'SOFT', target.hardware_fpu}
    modes = {'soft': 'SOFT', 'hardware': target.hardware_fpu}
    selected = None if requested == 'auto' else modes.get(requested)
    if requested not in ('auto', *modes) or (requested == 'hardware' and selected == 'SOFT'):
        raise ValueError(f'TARGET003: FPU mode {requested!r} is unavailable on {target.name}')
    for directive in directives:
        mode = directive['mode']
        location = f"{directive['path']}({directive['line']},{directive['column']})"
        if mode not in allowed:
            raise ValueError(f'{location}: TARGET003: FPUTYPE {mode} is unavailable on {target.name}')
        if selected is not None and selected != mode:
            raise ValueError(f'{location}: TARGET003: Conflicting project-wide FPU modes {selected} and {mode}')
        selected = mode
    return selected or target.hardware_fpu
