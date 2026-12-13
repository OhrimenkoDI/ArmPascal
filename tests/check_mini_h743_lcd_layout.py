"""Verify formatted LCD rows and their bounds in the built ArmPascal application."""
import struct

from check_mini_h743 import OUT, Program, UC_ARM_REG_SP


def verify(path, panel_width, panel_height):
    p = Program(path)
    displays = []
    seconds = iter((1, 2))
    ticks = iter((42, 0xFFFFFFFF))
    iterations = 0

    def calendar(_date, time, *_):
        p.cpu.mem_write(time, bytes([12, 34, next(seconds)]))

    def screen(x, y, width, height):
        sp = p.cpu.reg_read(UC_ARM_REG_SP)
        size, pointer = struct.unpack('<II', p.cpu.mem_read(sp, 8))
        value = bytes(p.cpu.mem_read(pointer, 48)).split(b'\x00', 1)[0].decode('ascii')
        assert x + width <= panel_width and y + height <= panel_height
        assert size in (12, 16) and size <= height and len(value)*(size//2) <= width
        displays.append((x, y, width, height, size, value))

    def blink(high, low, *_):
        nonlocal iterations
        assert (high, low) == (3, 500)
        iterations += 1
        if iterations == 2:
            p.stop()

    p.skip('MPU_Config', 'CPU_CACHE_Enable', 'HAL_Init', 'SystemClock_Config',
           'MX_GPIO_Init', 'MX_RTC_Init', 'MX_SPI4_Init', 'MX_TIM1_Init', 'LCD_Test')
    p.hook('RTC_CalendarShow', calendar)
    p.hook('HAL_GetTick', lambda *_: next(ticks))
    p.hook('LCD_ShowString', screen)
    p.hook('snprintf')
    p.hook('LED_Blink', blink)
    p.execute()
    if panel_height == 80:
        assert displays == [(4, 62, 156, 12, 12, 'Time 12:34  T:        42'),
                            (4, 62, 156, 12, 12, 'Time 12 34  T:4294967295')], displays
    else:
        assert displays == [(4, 58, 124, 16, 16, 'Time: 12:34'),
                            (4, 74, 124, 12, 12, 'Tick:         42 ms'),
                            (4, 58, 124, 16, 16, 'Time: 12 34'),
                            (4, 74, 124, 12, 12, 'Tick: 4294967295 ms')], displays
    assert struct.unpack('<I', p.cpu.mem_read(p.symbols['LCDTestFrames'], 4))[0] == 2


def main():
    project = '03-LCD_Test'
    for variant, width, height in ((project, 160, 80), (project+'_1_8', 128, 160)):
        for profile in ('debug', 'release'):
            verify(OUT/project/variant/profile/'arm-pascal.elf', width, height)
            print(f'{variant} / {profile}: rows fit {width}x{height}, RTC and UINT32 tick verified')


if __name__ == '__main__':
    main()
