from pathlib import Path
import tempfile
import unittest

from compat.fixes import prepare_fixed_sources
from compat.frontend import translate
from compat.gpio_mmio_f767 import FIX, TARGET, verify_project
from compat.project import read_source


ROOT = Path(__file__).resolve().parents[1]
ETHERNET = ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Window/Ethernet'
SOURCES = [ETHERNET/name for name in ('HAL_STM32F7xx.mpas','HAL_Ethernet.mpas')]


@unittest.skipUnless(all(path.is_file() for path in SOURCES),'GOZ-Window snapshot is not installed')
class GPIOMMIOTests(unittest.TestCase):
    def setUp(self):
        self.texts = [read_source(path)[0] for path in SOURCES]
        _, _, self.applied = prepare_fixed_sources(SOURCES,self.texts,(FIX,))

    def test_pinned_pair_and_target(self):
        fixed, remaining, applied = prepare_fixed_sources(
            SOURCES,self.texts,(FIX,'goz-window-scb-cache-sfr'))
        self.assertEqual(fixed,self.texts)
        self.assertFalse(remaining)
        self.assertEqual(verify_project(SOURCES,fixed,applied,TARGET),
                         {str(SOURCES[0]):'registers',str(SOURCES[1]):'caller'})
        with self.assertRaisesRegex(ValueError,'requires STM32F767ZI'):
            verify_project(SOURCES,self.texts,self.applied,'STM32H743VI')
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/SOURCES[1].name
            path.write_bytes(SOURCES[1].read_bytes()+b' ')
            changed=[SOURCES[0],path]
            with self.assertRaisesRegex(ValueError,'FIX001.*goz-window-gpio-mmio'):
                prepare_fixed_sources(changed,[read_source(p)[0] for p in changed],(FIX,))

    def test_layout_address_signature_and_call_are_checked(self):
        cases = (
            (0,'Array[0..1] of DWord;','Array[0..2] of DWord;','proven tgpio_typedef layout'),
            (0,'GPIOG                           : DWord   = AHB1PERIPH_BASE + 0x1800;',
               'GPIOG                           : DWord   = AHB1PERIPH_BASE + 0x1C00;','proven value of gpiog'),
            (0,'GPIOx : pGPIO_TypeDef; GPIO_Init : pGPIO_InitTypeDef','GPIOx : DWord; GPIO_Init : pGPIO_InitTypeDef',
               'unchanged HAL_GPIO_Init signature'),
            (0,'^TGPIO_TypeDef;','^TSYSCFG_TypeDef;','proven value of pgpio_typedef'),
            (1,'HAL_GPIO_Init(GPIOG, @GPIO_InitStructure);','HAL_GPIO_Init(GPIOF, @GPIO_InitStructure);',
               'proven HAL_GPIO_Init call for gpiog'),
            (1,'HAL_GPIO_Init(@mmGPIOA, @GPIO_InitStructure);',
               'HAL_GPIO_Init(@mmGPIOA, @GPIO_InitStructure); mmGPIOA.MODER:=0;',
               'unauthorized direct access'),
        )
        for i, original, changed, diagnostic in cases:
            self.assertIn(original,self.texts[i])
            texts=self.texts.copy()
            texts[i]=texts[i].replace(original,changed,1)
            with self.subTest(changed=changed), self.assertRaisesRegex(ValueError,diagnostic):
                verify_project(SOURCES,texts,self.applied,TARGET)

    def test_all_direct_alias_references_are_checked(self):
        for code in ('PointerValue:=@mmGPIOD;', 'PointerValue:=@mmSYSCFG;', 'HAL_GPIO_Init(@mmGPIOA,@State);'):
            other=f'unit Other; implementation begin {code} end.'
            with self.subTest(code=code), self.assertRaisesRegex(ValueError,'outside the proven call sites'):
                verify_project([*SOURCES,Path('Other.mpas')],[*self.texts,other],self.applied,TARGET)

    def test_numeric_g_is_lowered_to_an_address_in_the_exact_call(self):
        source="""unit HAL_Ethernet;
procedure Use;
implementation
procedure Use;
begin
  HAL_GPIO_Init(@mmGPIOA, @GPIO_InitStructure);
  HAL_GPIO_Init(@mmGPIOB, @GPIO_InitStructure);
  HAL_GPIO_Init(@mmGPIOC, @GPIO_InitStructure);
  HAL_GPIO_Init(GPIOG, @GPIO_InitStructure);
end;
end.
"""
        output,_=translate(source,target=TARGET,gpio_mmio_role='caller')
        self.assertIn('HAL_GPIO_Init(@mmGPIOG, @GPIO_InitStructure);',output)
        self.assertEqual(output.count('{$OPTIMIZATION NOCSE}'),1)
