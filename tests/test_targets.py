import struct
import unittest
from compat.targets import get_target, TARGETS
from compat.armbuild import board_sources, validate_image
from compat.gpio import gpio_profile


class TargetTests(unittest.TestCase):
    def test_explicit_target_profiles(self):
        self.assertEqual(len(TARGETS),13)
        self.assertEqual(get_target('stm32h743vi').ram_base,0x24000000)
        self.assertEqual(get_target('STM32F767ZI').ram_base,0x20020000)
        for value in ['unknown','',None]:
            with self.subTest(value=value),self.assertRaisesRegex(ValueError,'TARGET001'):
                get_target(value)

    def test_generated_core_sources_do_not_configure_board_peripherals(self):
        target=get_target('STM32H743VI')
        startup,unit=board_sources(target)
        self.assertIn('.cpu cortex-m7',startup)
        vectors=startup.split('g_vectors:',1)[1].split('.section .text.startup',1)[0]
        words=[word.strip() for line in vectors.splitlines() if '.word ' in line
               for word in line.split('.word ',1)[1].split(',')]
        self.assertEqual(len(words),166)
        self.assertEqual(tuple(i-16 for i,word in enumerate(words) if i>=16 and word=='0'),
                         target.reserved_irqs)
        self.assertLess(startup.index('strd r2, r3, [r0], #8'), startup.index('ldr r0, =_etext'))
        self.assertNotIn('.Lclear_axi_sram',board_sources(get_target('STM32F767ZI'))[0])
        self.assertIn('unit STM32H743;',unit)
        self.assertIn('ldr r0, [r0]',unit)
        self.assertNotIn('BoardInit',unit)

    def test_h723_uses_only_unshared_axi_sram(self):
        target = get_target('stm32h723zg')
        self.assertEqual((target.flash_bytes, target.ram_base, target.stack_top),
                         (0x100000, 0x24000000, 0x24020000))
        self.assertEqual((target.hardware_fpu, target.vector_bytes, len(target.reserved_irqs)),
                         ('VFPV3_D16', 716, 26))
        startup, _ = board_sources(target)
        self.assertLess(startup.index('strd r2, r3, [r0], #8'), startup.index('ldr r0, =_etext'))

    def test_weact_targets_use_their_own_memory_limits(self):
        for name, flash, stack, linker in (
                ('STM32C011F6', 0x8000, 0x20001800, 'STM32G030F6'),
                ('STM32G031F8', 0x10000, 0x20002000, 'STM32G030F6'),
                ('STM32H750VB', 0x20000, 0x24080000, 'STM32H743VI')):
            target = get_target(name)
            self.assertEqual((target.flash_bytes, target.stack_top, target.linker_device), (flash, stack, linker))

    def test_f103_profile_uses_the_medium_density_fpc_device(self):
        target = get_target('stm32f103rb')
        self.assertEqual((target.arch, target.unit, target.linker_device),
                         ('ARMV7M', 'STM32F10X_MD', 'STM32F103XB'))
        self.assertEqual((target.flash_bytes, target.ram_bytes, target.stack_top),
                         (0x20000, 0x5000, 0x20005000))
        self.assertEqual((target.hardware_fpu, target.irqs), ('SOFT', 43))

    def test_f405_reserved_slots_are_specific_to_the_device(self):
        target = get_target('stm32f405rg')
        self.assertEqual((target.flash_bytes, target.ram_bytes, target.irqs),
                         (0x100000, 0x20000, 82))
        self.assertEqual((target.hardware_fpu, target.reserved_irqs),
                         ('FPV4_S16', (61, 62, 78, 79)))

    def test_f407_layout_and_reserved_irq(self):
        target = get_target('stm32f407vg')
        self.assertEqual((target.flash_bytes, target.ram_bytes, target.stack_top),
                         (0x100000, 0x20000, 0x20020000))
        self.assertEqual((target.hardware_fpu, target.reserved_irqs), ('FPV4_S16', (79,)))
        gpio = gpio_profile(target.name)
        self.assertEqual(gpio.registers['GPIOC_ODR'], 0x40020814)
        self.assertEqual(gpio.resolve('GPIOA_IDR', 1), 0x42400204)

    def test_image_validation_rejects_bad_stack_vectors_and_ram(self):
        for target in TARGETS.values():
            base=target.flash_base+target.vector_bytes
            data=bytearray(struct.pack('<II',target.stack_top,base|1)+b'\0'*(target.vector_bytes-8)+b'\0'*32)
            symbols={'_START':base,'g_vectors':target.flash_base,'_data':target.ram_base,
                     '_edata':target.ram_base+4,'_bss_start':target.ram_base+4,'_bss_end':target.ram_base+8}
            validate_image(target,data,symbols)
            for offset,value in [(0,target.stack_top+4),(4,base),(8,0xffffffff)]:
                bad=bytearray(data);struct.pack_into('<I',bad,offset,value)
                with self.subTest(target=target.name,offset=offset),self.assertRaisesRegex(ValueError,'TARGET002'):
                    validate_image(target,bad,symbols)
            with self.assertRaisesRegex(ValueError,'TARGET002'):
                validate_image(target,data,dict(symbols,_bss_end=target.stack_top))


if __name__=='__main__':unittest.main()
