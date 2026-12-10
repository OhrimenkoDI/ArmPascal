import unittest
from compat.frontend import CompatibilityError, translate
from compat.gpio import gpio_profile,render_gpio_unit
from compat.libraries import resolve_libraries


class GPIOTests(unittest.TestCase):
    def test_exact_profiles_and_aliases(self):
        for target,base,band in [('STM32G030F6',0x50000000,False),
            ('STM32F401CC',0x40020000,True),('STM32F401RC',0x40020000,True),
            ('STM32F401RE',0x40020000,True),('STM32F767ZI',0x40020000,False),
            ('STM32H743VI',0x58020000,False)]:
            p=gpio_profile(target);self.assertEqual(p.port_a,base);self.assertEqual(p.bit_band,band)
            self.assertEqual(p.registers['GPIOB_ODR'],base+0x414)
            self.assertEqual(p.resolve('gpioa_odr',2,write=True),0x42400288 if band else base+0x14)
            self.assertEqual(p.resolve('GPIOA_IDR',1),0x42400204 if band else base+0x10)

    def test_f401_port_c_and_other_target_guard(self):
        for target in ('STM32F401CC','STM32F401RC','STM32F401RE'):
            p=gpio_profile(target)
            self.assertEqual(p.registers['GPIOC_IDR'],0x40020810)
            self.assertEqual(p.registers['GPIOC_ODR'],0x40020814)
            for bit in range(16):
                self.assertEqual(p.resolve('GPIOC_ODR',bit,write=True),0x42410280+4*bit)
                self.assertEqual(p.resolve('GPIOC_IDR',bit),0x42410200+4*bit)
            with self.assertRaisesRegex(ValueError,'GPIO003'):p.resolve('GPIOC_IDR',1,write=True)
        with self.assertRaisesRegex(ValueError,'GPIO001'):
            gpio_profile('STM32G030F6').resolve('GPIOC_ODR',13)

    def test_f767_ports_c_through_g(self):
        profile = gpio_profile('STM32F767ZI')
        addresses = {'C': 0x40020800, 'D': 0x40020C00, 'E': 0x40021000,
                     'F': 0x40021400, 'G': 0x40021800}
        for port, address in addresses.items():
            self.assertEqual(profile.resolve(f'GPIO{port}_IDR', 15), address + 0x10)
            self.assertEqual(profile.resolve(f'GPIO{port}_ODR', 0, write=True), address + 0x14)
            with self.assertRaisesRegex(ValueError, 'GPIO003'):
                profile.resolve(f'GPIO{port}_IDR', 0, write=True)
        with self.assertRaisesRegex(ValueError, 'GPIO001'):
            profile.resolve('GPIOH_ODR', 13)

    def test_h743_full_gpio_range_and_register_permissions(self):
        profile = gpio_profile('STM32H743VI')
        for port, address in zip('ABCDEFGHIJK', range(0x58020000,0x58022C00,0x400)):
            self.assertEqual(profile.resolve(f'GPIO{port}_IDR', 0), address + 0x10)
            self.assertEqual(profile.resolve(f'GPIO{port}_ODR', 15, write=True), address + 0x14)
            with self.assertRaisesRegex(ValueError, 'GPIO003'):
                profile.resolve(f'GPIO{port}_IDR', 0, write=True)
        with self.assertRaisesRegex(ValueError, 'GPIO001'):
            profile.resolve('GPIOL_ODR', 0)
        source = 'program P;var Led:sbit at GPIOK_ODR.15;begin Led:=1;end.'
        code, _ = translate(source, target='STM32H743VI')
        self.assertIn('APCWriteGPIOBit($58022814, 15, $1)', code)

    def test_h723_ports_follow_the_h7_map_and_skip_i(self):
        profile = gpio_profile('STM32H723ZG')
        self.assertEqual(profile.resolve('GPIOA_IDR', 0), 0x58020010)
        self.assertEqual(profile.resolve('GPIOJ_ODR', 2, write=True), 0x58022414)
        self.assertEqual(profile.resolve('GPIOK_ODR', 2, write=True), 0x58022814)
        with self.assertRaisesRegex(ValueError,'GPIO001'):
            profile.resolve('GPIOI_IDR', 0)

    def test_h7_rejects_reserved_ahb1_clock_bits(self):
        for target in ('STM32H743VI', 'STM32H723ZG'):
            for bit in (2,3,4):
                source = f'program P;var B:sbit at RCC_AHB1ENR.B{bit};begin B:=1;end.'
                with self.subTest(target=target, bit=bit), self.assertRaisesRegex(
                    CompatibilityError,'MP022.*RCC_AHB1ENR bits 2..4 are reserved'
                ):
                    translate(source, target=target)

    def test_h7_clock_register_library_is_explicit_and_checks_shadowing(self):
        source = 'program P;begin RCC_CR := RCC_CR or 1;end.'
        translated, _ = translate(source, target='STM32H743VI', libraries=['clock-registers-h7'])
        self.assertIn('MikroClockRegistersH7', translated)
        with self.assertRaisesRegex(ValueError,'LIB001'):
            resolve_libraries(['clock-registers-h7'],'STM32F767ZI')
        with self.assertRaisesRegex(CompatibilityError,'MP023.*RCC_CR'):
            translate('program P;var RCC_CR:DWord;begin end.', target='STM32H743VI',
                      libraries=['clock-registers-h7'])

    def test_h7_dma_clock_aliases_bind_known_controller_bits(self):
        source = 'program P;begin DMA1EN_bit:=1;while DMA2EN_bit=0 do Nop;end.'
        code, _ = translate(source, target='STM32H743VI', libraries=['clock-registers-h7'])
        self.assertIn('APCH7WriteDMAClock(1,1)', code)
        self.assertIn('APCH7ReadDMAClock(2)=0', code)
        with self.assertRaisesRegex(CompatibilityError,'MP024'):
            translate(source.replace('DMA1EN_bit:=1','DMA1EN_bit:=2'),
                      target='STM32H743VI', libraries=['clock-registers-h7'])

    def test_f767_digital_runtime_is_explicit_and_target_bound(self):
        name = 'gpio-f767'
        target = 'STM32F767ZI'
        library, = resolve_libraries([name], target)
        source = 'program P;begin GPIO_Digital_Output(@GPIOC_ODR, _GPIO_PINMASK_11);end.'
        selected, _ = translate(source, target=target, libraries=[name])
        default, _ = translate(source, target=target)
        self.assertIn(library.unit, selected)
        self.assertNotIn(library.unit, default)
        self.assertTrue({f'gpio{port}_base' for port in 'abcdefg'} <= library.names)
        with self.assertRaisesRegex(ValueError, 'LIB001'):
            resolve_libraries([name], 'STM32F401RC')
        with self.assertRaisesRegex(CompatibilityError, 'MP023'):
            translate('program P;var GPIOG_BASE:dword;begin end.', target=target, libraries=[name])

    def test_invalid_binding_rejected(self):
        p=gpio_profile('STM32F401RC')
        for name,bit,write in [('GPIOA_IDR',0,True),('GPIOA_BSRR',1,True),
            ('RCC_AHB1ENR',1,False),('GPIOD_ODR',1,True),('GPIOA_ODR',16,True),
            ('GPIOA_ODR',-1,True),('GPIOA_ODR',True,False),('GPIOA_ODR','2',False)]:
            with self.subTest(name=name,bit=bit),self.assertRaises(ValueError):p.resolve(name,bit,write=write)
        with self.assertRaises(ValueError):gpio_profile('STM32F103')

    def test_f103_cannot_use_another_devices_gpio_map(self):
        with self.assertRaisesRegex(ValueError, 'GPIO001.*STM32F103RB'):
            render_gpio_unit('STM32F103RB')
        source = 'program P;var Led:sbit at GPIOA_ODR.2;begin Led:=1;end.'
        with self.assertRaisesRegex(CompatibilityError, 'MP022.*GPIO001.*STM32F103RB'):
            translate(source, target='STM32F103RB')

    def test_generator_is_target_specific_ascii_crlf(self):
        m4=render_gpio_unit('STM32F401RC');m7=render_gpio_unit('STM32F767ZI')
        self.assertIn('FPC_MCU_STM32F401RC',m4);self.assertIn('$42000000 +',m4)
        self.assertNotIn('$42000000',m7);self.assertIn('Prior := Read32(RegisterAddress)',m7)
        for text, first_access in ((m4, 'PLongWord('), (m7, 'Read32(')):
            text.encode('ascii')
            self.assertNotIn('\n', text.replace('\r\n', ''))
            implementation = text.index('implementation')
            for routine in ('function APCReadGPIOBit', 'procedure APCWriteGPIOBit'):
                body = text.index(routine, implementation)
                self.assertLess(text.index('then Halt(203)', body), text.index(first_access, body))


if __name__=='__main__':unittest.main()
