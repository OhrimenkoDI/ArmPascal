import unittest
from compat.frontend import translate,CompatibilityError,compiler_location
from compat.libraries import resolve_libraries


class RuntimeLibraryTests(unittest.TestCase):
    def test_explicit_and_default(self):
        source='program P;begin GPIO_Digital_Output(@GPIOA_BASE,_GPIO_PINMASK_2);end.'
        original,_=translate(source,target='STM32F401RC')
        code,_=translate(source,target='STM32F401RC',libraries=['gpio-f401'])
        self.assertNotIn('MikroGPIOF401',original);self.assertEqual(code.count('MikroGPIOF401'),1)
        self.assertIn('GPIO_Digital_Output(@GPIOA_BASE,_GPIO_PINMASK_2)',code)
        code,_=translate('unit U;procedure Init;implementation procedure Init;begin GPIO_Digital_Input(@GPIOB_BASE,1);end;end.',target='STM32F401CC',libraries=['gpio-f401'])
        self.assertIn('interface uses MikroTypes, MikroCompat, MikroStrings, MikroGPIOF401;',code)

    def test_selection_validation(self):
        for ids,target in [(['missing'],'STM32F401RC'),(['gpio-f401'],None),(['gpio-f401'],'STM32G030F6'),(['gpio-f401','gpio-f401'],'STM32F401RE')]:
            with self.subTest(ids=ids,target=target),self.assertRaisesRegex(ValueError,'LIB001'):resolve_libraries(ids,target)

    def test_shadowing_and_scopes(self):
        sources=['program GPIO_Digital_Input;begin end.',
            'program P;var GPIOA_BASE:dword;begin end.',
            'program P;const _GPIO_PINMASK_1=7;begin end.',
            'program P;procedure GPIO_Digital_Input;begin end;begin end.',
            'program P;procedure A(GPIOB_BASE:dword);begin end;begin end.',
            'program P;type E=(Foo,_GPIO_PINMASK_ALL);begin end.',
            'program P;uses MikroGPIOF401;begin end.',
            'program P;type R=record GPIOA_BASE:dword;end;begin end.',
            'program P;begin with R do GPIO_Digital_Input(@GPIOA_BASE,1);end.']
        for source in sources:
            with self.subTest(source=source),self.assertRaises(CompatibilityError) as e:
                translate(source,target='STM32F401RC',libraries=['gpio-f401'])
            self.assertEqual(e.exception.code,'MP023')

    def test_source_map(self):
        source='program P;\nbegin\nGPIO_Digital_Output(@GPIOA_BASE,1);\nend.'
        code,m=translate(source,target='STM32F401RC',libraries=['gpio-f401'])
        offset=code.index('GPIO_Digital_Output');prefix=code[:offset]
        self.assertEqual(compiler_location(m,prefix.count('\n')+1,len(prefix.rsplit('\n',1)[-1])+1),(3,1))
