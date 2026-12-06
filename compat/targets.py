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
    Target('STM32F401CC','cortex-m4','ARMV7EM','STM32F401XX',0x40000,0x20000000,0x10000,85,'SRAM'),
    Target('STM32F401RC','cortex-m4','ARMV7EM','STM32F401XX',0x40000,0x20000000,0x10000,85,'SRAM'),
    Target('STM32F401RE','cortex-m4','ARMV7EM','STM32F401XX',0x80000,0x20000000,0x18000,85,'SRAM'),
    Target('STM32F767ZI','cortex-m7','ARMV7EM','STM32F767',0x200000,0x20020000,0x60000,110,'SRAM1 + SRAM2; DTCM excluded'),
    Target('STM32H743VI','cortex-m7','ARMV7EM','STM32H743',0x200000,0x24000000,0x80000,150,'AXI SRAM; DTCM and D2/D3 excluded'),
]}


def get_target(name):
    try:
        return TARGETS[name.upper()]
    except (KeyError, AttributeError):
        raise ValueError('TARGET001: Unsupported target '+str(name)) from None
