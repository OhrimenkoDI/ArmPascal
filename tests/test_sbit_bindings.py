import unittest
from compat.frontend import tokenize,CompatibilityError,translate
from compat.callback_project import CallbackProject
from compat.sbit_bindings import bind_local_sbits


def bind(source,*units,target='STM32F401RC'):
    project=CallbackProject([source,*units],['main',*[f'u{i}' for i in range(len(units))]])
    return bind_local_sbits(project.modules[0].tokens,'main',target,project)


class SBitBindingTests(unittest.TestCase):
    def test_program_and_cpu_addresses(self):
        source='program P;var Led:sbit at GPIOA_ODR.2;Key:sbit at GPIOB_IDR.B15;begin Led:=Key;end.'
        for target,base in [('STM32G030F6',0x50000000),('STM32F401CC',0x40020000),
            ('STM32F401RC',0x40020000),('STM32F401RE',0x40020000),
            ('STM32F767ZI',0x40020000),('STM32H743VI',0x58020000)]:
            b=bind(source,target=target)
            self.assertEqual((b['led'].address,b['key'].address,b['key'].bit),(base+0x14,base+0x410,15))
            self.assertFalse(b['led'].public)
            self.assertIn('xor 1',b['led'].inverted_expression())
            self.assertIn('APCWriteGPIOBit',b['led'].write_statement('Payload'))
            with self.assertRaisesRegex(ValueError,'GPIO003'):b['key'].write_statement('1')

    def test_unit_interface_prototypes_and_private(self):
        for header in ('unit U;','unit U;interface'):
            b=bind(header+' procedure Init;function Ready:boolean;var OutBit:sbit at GPIOA_ODR.B0;implementation var InBit:sbit at GPIOB_IDR.1;procedure Init;begin OutBit:=InBit;end;end.')
            self.assertTrue(b['outbit'].public);self.assertFalse(b['inbit'].public)

    def test_scope_and_shape_rejections(self):
        cases=[
            'program P;procedure F;var Led:sbit at GPIOA_ODR.2;begin end;begin end.',
            'unit U;procedure F(Led:sbit at GPIOA_ODR.2);implementation end.',
            'program P;type R=record Led:sbit at GPIOA_ODR.2;end;begin end.',
            'program P;const Led:sbit at GPIOA_ODR.2;begin end.',
            'program P;var A,Led:sbit at GPIOA_ODR.2;begin end.',
            'program P;var Led:sbit at GPIOA_ODR.16;begin end.',
            'program P;var Led:sbit at GPIOA_ODR.$2;begin end.',
            'program P;var Led:sbit at GPIOA_ODR.N;begin end.',
            'program P;var Led:sbit at GPIOA_ODR.2+1;begin end.',
            'program P;var Led:sbit at GPIOD_ODR.2;begin end.',
            'program P;var Led:sbit at DMA2_HIFCR.B9;begin end.',
            'program P;var Led:sbit at GPIOA_ODR.2;led:sbit at GPIOB_ODR.2;begin end.',
            'program P;var Led:sbit at GPIOA_ODR.2;procedure F(Led:byte);begin end;begin end.',
            'program P;var Led:sbit at GPIOA_ODR.2;procedure F;var Led:byte;begin end;begin end.',
            'program P;var Led:sbit at GPIOA_ODR.2;procedure F;procedure Led;begin end;begin end;begin end.',
            'program P;var Led:sbit at GPIOA_ODR.2;GPIOA_ODR:dword;begin end.',
            'program P;var GPIOA_ODR:sbit at GPIOB_ODR.2;begin end.',
            'program P;var APCReadGPIOBit:sbit at GPIOA_ODR.2;begin end.',
            'program P;var Led:sbit at GPIOA_ODR.2;procedure F(GPIOB_IDR:dword);begin end;begin end.',
            'program P;type E=(Led,Other);var Led:sbit at GPIOA_ODR.2;begin end.',
            'program P;type E=(GPIOA_ODR,Other);var Led:sbit at GPIOA_ODR.2;begin end.',
            'program Led;var Led:sbit at GPIOA_ODR.2;begin end.',
            'program P;var Led:sbit at GPIOA_ODR.2;begin with R do Led:=1;end.',
            'program P;var Led:sbit at GPIOA_ODR.2;begin Sink(@Led);end.',
            'program P;var Led:sbit at GPIOA_ODR.2;begin R.Led:=1;end.',
            'unit U;procedure F;implementation procedure F;begin Led:=1;end;var Led:sbit at GPIOA_ODR.2;end.',
            'unit U;const X=Led;var Led:sbit at GPIOA_ODR.2;implementation end.',
        ]
        for source in cases:
            with self.subTest(source=source),self.assertRaises(CompatibilityError) as c:bind(source)
            self.assertEqual(c.exception.code,'MP022')

    def test_chained_aliases_reuse_permissions_and_storage(self):
        source = ('program P;var First:sbit at GPIOA_ODR.2; Second:sbit at First;'
                  'Third:sbit at Second; InBit:sbit at GPIOB_IDR.8; InAlias:sbit at InBit;'
                  'Pending:sbit at DMA2_HISR.10; ReadAlias:sbit at Pending;'
                  'Clear:sbit at DMA2_HIFCR.10; ClearAlias:sbit at Clear;'
                  'OutValue:DWord; begin Third:=1; OutValue:=InAlias; end.')
        aliases = bind(source)
        first, third = aliases['first'], aliases['third']
        self.assertEqual((third.register, third.address, third.bit), (first.register, first.address, first.bit))
        self.assertEqual(third.write_statement('1'), first.write_statement('1'))
        self.assertEqual(aliases['readalias'].read_expression(), aliases['pending'].read_expression())
        self.assertEqual(aliases['clearalias'].write_statement('1'), aliases['clear'].write_statement('1'))
        with self.assertRaisesRegex(ValueError,'GPIO003'):aliases['inalias'].write_statement('1')
        with self.assertRaisesRegex(ValueError,'SER004'):aliases['readalias'].write_statement('1')
        with self.assertRaisesRegex(ValueError,'SER003'):aliases['clearalias'].read_expression()
        compiled, mapping = translate(source, target='STM32F401RC')
        self.assertTrue(mapping['requiresGPIO'])
        self.assertNotIn('Third', compiled)

    def test_chained_alias_rejects_missing_forward_self_and_imported_targets(self):
        for source in (
            'program P;var SelfBit:sbit at SelfBit;begin end.',
            'program P;var LoopA:sbit at LoopB;LoopB:sbit at LoopA;begin end.',
            'program P;var Early:sbit at Late;Late:sbit at GPIOA_ODR.2;begin end.',
            'program P;var Storage:DWord;Other:sbit at Storage;begin end.',
            'program P;var Other:sbit at GPIOA_ODR;begin end.',
        ):
            with self.subTest(source=source), self.assertRaisesRegex(CompatibilityError, 'previously declared'):
                bind(source)
        with self.assertRaisesRegex(CompatibilityError, 'same module'):
            bind('program P;uses U;var Other:sbit at Imported;begin end.',
                 'unit U;var Imported:sbit at GPIOA_ODR.2;implementation end.')

    def test_import_resolution_and_shadowing(self):
        source='unit M;uses U;procedure Init;var Led:sbit at GPIOA_ODR.2;implementation end.'
        self.assertIn('led',bind(source,'unit U;var Other:word;implementation end.'))
        for units in [(),('unit U;var Led:byte;implementation end.',),
            ('unit U;type E=(GPIOA_ODR,Z);implementation end.',),
            ('unit U;procedure Led;implementation end.',),
            ('unit U;implementation end.','unit U;implementation end.')]:
            with self.subTest(units=units),self.assertRaises(CompatibilityError):bind(source,*units)
        self.assertIn('led',bind(source,'unit U;implementation var Led:byte;end.'))

    def test_f767_sbit_can_bind_a_previously_declared_module_dword(self):
        source = ('program P;var Storage:DWord; Bit0:sbit at Storage.0;'
                  ' Bit31:sbit at Storage.31; Alias:sbit at Bit0;'
                  'begin Alias:=Bit31;end.')
        bindings = bind(source, target='STM32F767ZI')
        self.assertEqual(bindings['alias'].ram_symbol,'Storage')
        self.assertEqual(bindings['bit31'].ram_width,32)
        generated, mapping = translate(source, target='STM32F767ZI')
        self.assertIn('APCReadRAMBit(System.PtrUInt(@Storage), 32, 31)', generated)
        self.assertIn('APCWriteRAMBit(System.PtrUInt(@Storage), 32, 0,', generated)
        self.assertTrue(mapping['requiresRAMBits'])
        self.assertFalse(mapping['requiresGPIO'])

    def test_f767_ordinary_ram_sbit_rejects_bad_storage_and_bit_position(self):
        cases = (
            'var Storage:DWord; Alias:sbit at Storage.32; begin end.',
            'var Alias:sbit at Storage.0; Storage:DWord; begin end.',
            'var Storage:Real; Alias:sbit at Storage.0; begin end.',
            'var Storage:DWord; absolute 0x20000200; Alias:sbit at Storage.0; begin end.',
            'var Storage:DWord; Alias:sbit at Storage.0; procedure F(Storage:DWord);begin end;begin end.',
        )
        for body in cases:
            with self.subTest(body=body), self.assertRaises(CompatibilityError) as error:
                bind('program P;'+body, target='STM32F767ZI')
            self.assertEqual(error.exception.code, 'MP022')

    def test_comments_coordinates_and_no_implicit_activation(self):
        source='program P;\nvar Led: { sbit at GPIOD_ODR.31 } sbit at GPIOA_ODR.B2;\nbegin Led:=1;end.'
        self.assertIn('led',bind(source))
        with self.assertRaises(CompatibilityError) as c:translate(source)
        self.assertEqual((c.exception.code,c.exception.line),('MP003',2))
        bad='program P;\nvar Led:sbit at DMA2_HIFCR.B9;begin end.'
        with self.assertRaises(CompatibilityError) as c:bind(bad)
        self.assertEqual((c.exception.code,c.exception.line,c.exception.column),('MP022',2,17))
        self.assertEqual(bind('program P;begin end.',target='unknown'),{})
        with self.assertRaises(CompatibilityError):bind(source,target='unknown')


if __name__=='__main__':unittest.main()
