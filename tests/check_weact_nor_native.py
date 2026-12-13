"""Verify native NOR Flash images, startup failures and the editor build path."""
import re
import struct
import check_weact_nor_usb_ram as usb
from check_weact_nor_usb_ram import arm, ROOT
from check_weact_sd_native import verify_native
from check_weact_sd_workspace import verify_workspace
from unicorn import UC_HOOK_MEM_WRITE

EXAMPLE = '06-SPIFlash_Test'
RCC = 0x58024400


def startup(image, symbols, fail):
    """Start from the vector table with nonzero SRAM. Mock HAL and the two devices."""
    cpu = usb.machine(image, symbols, arm.FLASH)
    cpu.mem_map(0xe000e000, 4096)  # CPACR used by RTL SysInitFPU
    cpu.mem_map(RCC & ~4095, 4096)
    stack, reset = struct.unpack_from('<II', image)
    assert stack == arm.RAM + 0x80000 and reset == symbols['_START'] | 1
    cpu.mem_write(arm.RAM, b'\xa5' * 0x80000)
    cpu.mem_write(0x5802480c, struct.pack('<I', 6))
    if fail != 'power':
        cpu.mem_write(0x58024804, struct.pack('<I', 0x2000))
    cpu.mem_write(RCC, struct.pack('<I', 0 if fail == 'hsi' else 4))
    cpu.mem_write(RCC+0x4c, struct.pack('<I', 0xb0))
    events, writes = [], []

    def write(machine, access, addr, size, value, data):
        assert size == 4
        writes.append((addr-RCC, value))

    def stub(machine, pc, width, name):
        if name == 'HALT':
            events.append(('halt', cpu.reg_read(arm.REGS[0])))
            cpu.emu_stop()
            return
        if name == 'MSCUSBPOLL':
            events.append('poll')
            if events[-2:] == ['poll', 'poll']:
                cpu.emu_stop()
                return
        elif name == 'NOROPEN':
            events.append(('spi','qspi')[cpu.reg_read(arm.REGS[0])])
        else:
            events.append({'HAL_INIT':'hal','MSCUSBSTART':'usb'}[name])
        cpu.reg_write(arm.REGS[0], int(events[-1] == fail))
        cpu.reg_write(arm.UC_ARM_REG_PC, cpu.reg_read(arm.UC_ARM_REG_LR))

    def ready(machine, pc, width, data):
        # The core reads RCC.CR repeatedly after enabling PLL1.
        if writes and writes[-1][0] == 0:
            cpu.mem_write(RCC, struct.pack('<I', 0x03000004))

    cpu.hook_add(UC_HOOK_MEM_WRITE, write, begin=RCC, end=RCC+0x3ff)
    for name in ('HAL_INIT','NOROPEN','MSCUSBSTART','MSCUSBPOLL','HALT','RD'):
        addr, = [v for k,v in symbols.items() if k.split('_$$_')[-1].split('$')[0] == name]
        if name == 'RD' and fail == 'pll':
            continue
        cpu.hook_add(arm.UC_HOOK_CODE, ready if name == 'RD' else stub,
                     name, begin=addr, end=addr)
    def check_runtime(machine, pc, width, data):
        start = symbols['_etext'] - arm.FLASH
        length = symbols['_edata'] - arm.RAM
        assert cpu.mem_read(arm.RAM, length) == image[start:start+length]
        assert not any(cpu.mem_read(arm.RAM+length, stack-arm.RAM-length))
        assert cpu.mem_read(0xe000ed08, 4) == struct.pack('<I', arm.FLASH)
        events.append('main')

    entry = symbols['PASCALMAIN']
    cpu.hook_add(arm.UC_HOOK_CODE, check_runtime, begin=entry, end=entry)
    cpu.reg_write(arm.UC_ARM_REG_SP, stack)
    cpu.emu_start(reset, symbols['_haltproc'], count=7000000)
    assert cpu.mem_read(0x5802480c, 4) == struct.pack('<I', 2)
    if fail == 'power':
        assert cpu.reg_read(arm.UC_ARM_REG_PC) == symbols['_haltproc']
        assert not events and not writes and cpu.mem_read(arm.RAM, 4) == b'\xa5'*4
        return
    assert events.pop(0) == 'main'
    cpacr, = struct.unpack('<I', cpu.mem_read(0xe000ed88, 4))
    assert cpacr & 0x00f00000 == 0x00f00000
    expected = [(0x28,0x100),(0x2c,0x20008),(0x30,0x0107025f),(0,0x01000004),(0x4c,0x80)]
    assert writes == ([] if fail == 'hsi' else expected[:-1] if fail == 'pll' else expected), writes
    sequence = ['hal','spi','qspi','usb']
    if fail in ('hsi','pll'):
        assert events == [('halt',1)], events
    elif fail:
        index = sequence.index(fail)
        assert events == sequence[:index+1]+[('halt',index+2)], events
    else:
        assert events == sequence+['poll','poll'], events


def verify(image, listing, code):
    symbols = {k:int(v,16) for v,k in re.findall(r'^([0-9a-f]{8}) [TtBbDd] (\S+)$', listing, re.M)}
    for part in ('W25Q','FLASH_ERASE','QSPI_TRANSMIT','QSPI_MEMORYMAPPED','SDSTART'):
        assert not any(part in k for k in symbols)
    cases = ['power','hsi','pll','hal','spi','qspi','usb',None]
    for failure in cases:
        startup(image, symbols, failure)
    return dict(emulated=True, startupCases=len(cases), usb=usb.emulate(image,symbols,arm.FLASH))


def main():
    native = verify_native(EXAMPLE, ROOT/'build/weact-nor-native', verify)
    builds = verify_workspace(EXAMPLE, ROOT/'build/weact-nor-workspace',
                              ('HSI 64','PLL1Q 48 MHz SPI1','HCLK 64 MHz QUADSPI',
                               'HSI48','dual NOR read-only'))
    def index(rows):
        return {(r['target'], r['profile']): r['binSha256'] for r in rows}
    assert len(index(native)) == 4 and index(native) == index(builds)


if __name__ == '__main__':
    main()
