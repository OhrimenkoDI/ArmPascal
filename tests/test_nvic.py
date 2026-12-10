import json,re,unittest
from pathlib import Path
from compat.frontend import translate,CompatibilityError
from compat.libraries import resolve_libraries
from compat.interrupts import vector_table

ROOT=Path(__file__).resolve().parents[1]

class NVICTests(unittest.TestCase):
    def test_selection_and_combination(self):
        source='program P;begin NVIC_IntEnable(IVT_INT_TIM2);NVIC_IntDisable(IVT_INT_TIM2);end.'
        code,_=translate(source,target='STM32F401CC',libraries=['nvic-f401','gpio-f401'])
        self.assertIn('MikroNVICF401',code);self.assertIn('MikroGPIOF401',code)
        self.assertIn('NVIC_IntEnable(IVT_INT_TIM2)',code)
        code,_=translate(source,target='STM32F401CC')
        self.assertNotIn('MikroNVICF401',code)
        for target in (None,'STM32G030F6','STM32F767ZI','STM32H743VI'):
            with self.subTest(target=target),self.assertRaisesRegex(ValueError,'LIB001'):resolve_libraries(['nvic-f401'],target)
        with self.assertRaisesRegex(ValueError,'LIB001'):resolve_libraries(['nvic-f401','nvic-f401'],'STM32F401RE')

    def test_vector_constants_and_runtime_allowlist_match_audit(self):
        source=(ROOT/'libraries/stm32/MikroNVICF401.pas').read_text()
        expected={r['legacyName']:r['vectorIndex'] for r in vector_table('STM32F401CC') if r['vectorIndex']>=16 and r['stHandler']!='0'}
        constants={n:int(v) for n,v in re.findall(r'(IVT_INT_\w+) = (\d+);',source)}
        self.assertEqual(constants,expected);self.assertEqual(len(constants),56)
        cases=re.search(r'case IVT of\s+([0-9,]+):',source)[1]
        self.assertEqual({int(v) for v in cases.split(',')},set(expected.values()))

    def test_f767_selection_and_constants_match_the_audited_table(self):
        target = 'STM32F767ZI'
        library, = resolve_libraries(['nvic-f767'],target)
        self.assertEqual(library.unit, 'MikroNVICF767')
        expected = {row['legacyName']:row['vectorIndex'] for row in vector_table(target)
                    if row['vectorIndex']>=16 and row['stHandler']!='0'}
        source = library.source.read_text(encoding='ascii')
        constants = {name:int(value) for name,value in re.findall(r'(IVT_INT_\w+) = (\d+);',source)}
        self.assertEqual(constants,expected)
        self.assertEqual(len(constants),108)
        with self.assertRaisesRegex(ValueError,'LIB001'):
            resolve_libraries(['nvic-f767'],'STM32F401RC')

    def test_h743_matches_external_vector_numbers_and_aliases(self):
        target = 'STM32H743VI'
        library, = resolve_libraries(['nvic-h743'], target)
        expected = {name: row['vectorIndex'] for row in vector_table(target)
                    if row['vectorIndex'] >= 16 and row['stHandler'] != '0'
                    for name in (row['legacyName'], *row.get('aliases', ()))}
        source = library.source.read_text(encoding='ascii')
        constants = {name: int(value) for name, value in re.findall(r'(IVT_INT_\w+) = (\d+);', source)}
        self.assertEqual(constants, expected)
        cases = re.search(r'case IVT of\s+([0-9,\s]+):', source)[1]
        self.assertEqual({int(value) for value in cases.split(',')}, set(expected.values()))
        self.assertEqual({name: constants[name] for name in ('IVT_INT_UART4', 'IVT_INT_UART7',
                         'IVT_INT_DMA2_STR4', 'IVT_INT_DMA2_STR6')},
                         {'IVT_INT_UART4': 68, 'IVT_INT_UART7': 98,
                          'IVT_INT_DMA2_STR4': 76, 'IVT_INT_DMA2_STR6': 85})
        with self.assertRaisesRegex(ValueError, 'LIB001'):
            resolve_libraries(['nvic-h743'], 'STM32H723ZG')

    def test_conflicts(self):
        for declaration in ('var IVT_INT_TIM2:dword;','procedure NVIC_IntEnable;begin end;',
                            'const IVT_INT_OTG_FS=0;','uses MikroNVICF401;',
                            'type E=(IVT_INT_TIM3,Other);'):
            with self.subTest(declaration=declaration),self.assertRaises(CompatibilityError) as err:
                translate('program P;'+declaration+'begin end.',target='STM32F401CC',libraries=['nvic-f401'])
            self.assertEqual(err.exception.code,'MP023')

    def test_irq_and_library_share_vector_without_source_redeclaration(self):
        source='program P;procedure H;iv IVT_INT_TIM2;ics ICS_AUTO;begin end;begin NVIC_IntEnable(IVT_INT_TIM2);end.'
        code,mapping=translate(source,target='STM32F401CC',libraries=['nvic-f401'])
        self.assertIn("public name 'APC_ISR_44';",code)
        self.assertEqual(mapping['interrupts'][0]['vectorIndex'],44)

if __name__=='__main__':unittest.main()
