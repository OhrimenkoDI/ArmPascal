import unittest
from compat.frontend import translate,CompatibilityError,compiler_location
from compat.ram_bits import render_ram_bits_unit


class RAMBitTests(unittest.TestCase):
    def test_widths_and_mixed_gpio(self):
        for kind,width in [('byte',8),('word',16),('integer',16),('dword',32),('longword',32),('longint',32)]:
            source=f'program P;var V:{kind};R:dword;begin V.{width-1}:=1;R:=not V.B0;end.'
            code,m=translate(source,target='STM32F401RC')
            self.assertTrue(m['requiresRAMBits']);self.assertFalse(m['requiresGPIO'])
            self.assertIn(f'APCWriteRAMBit(System.LongWord(@V), {width}, {width-1}, $1)',code)
            self.assertIn('xor 1',code)
        code,m=translate('program P;var V:longint;Led:sbit at GPIOA_ODR.2;begin Led:=V.23;V.31:=Led;end.',target='STM32F401RC')
        self.assertTrue(m['requiresGPIO']);self.assertTrue(m['requiresRAMBits'])

    def test_scopes_record_fields_and_source_map(self):
        source='program P;type T=record b0:byte;end;var V,W:word;R:T;procedure Local;begin V.0:=1;W.15:=V.0;R.b0:=7;end;begin V.0:=0;end.'
        code,m=translate(source,target='STM32F401RC')
        self.assertIn('R.b0:=7',code);self.assertEqual(code.count('APCWriteRAMBit('),3)
        source='program P;\nvar V:byte;\nbegin\n V.7:=1;\nend.'
        code,m=translate(source,target='STM32F401RC')
        off=code.index('APCWriteRAMBit(');row=code[:off].count('\n')+1;col=len(code[:off].rsplit('\n',1)[-1])+1
        self.assertEqual(compiler_location(m,row,col),(4,2))

    def test_unsupported_storage_and_context_fail_closed(self):
        for decl,body in [
            ('var V:byte;','V.8:=1;'),('var V:word;','V.B16:=1;'),('var V:longint;','V.32:=1;'),
            ('var V:boolean;','V.0:=1;'),('var V:real;','V.0:=1;'),('const V:byte=0;','V.0:=1;'),
            ('var V:byte;','Inc(V.0);'),('var V:array[0..1]of byte;','V[0].0:=1;'),('var V:^byte;','V^.0:=1;'),('var V:byte;','V.0:=2;'),('var V:byte;','V.0:=-1;'),
            ('var V:byte;','for V.0:=0 to 1 do V:=0;'),('var V:byte;','if V.0 then V:=0;'),
            ('var V:byte;','V:=SizeOf(V.0);'),('var V:byte;','V:=@V.0;'),
            ('var V:byte;','with V do V.0:=1;'),('','GPIOC_ODR.0:=1;'),
            ('type E=(V);','V.0:=1;')]:
            with self.subTest(decl=decl,body=body),self.assertRaises(CompatibilityError):
                translate('program P;'+decl+'begin '+body+'end.',target='STM32F401RC')
        for name in ('APCRAMBits','APCReadRAMBit','APCWriteRAMBit'):
            with self.assertRaises(CompatibilityError):translate(f'program P;var {name}:byte;begin end.',target='STM32F401RC')
        with self.assertRaises(CompatibilityError):translate('program P;uses U;var V:byte;begin V.0:=1;end.',target='STM32F401RC')

    def test_f767_writes_bits_of_a_public_nested_dword(self):
        from compat.string_project import StringProject

        unit = ('unit Storage; type TInner = record Flags: DWord; end;'
                ' TOuter = record Inner: TInner; end;'
                ' var Item: TOuter; Tick: Word; implementation end.')
        source = 'program P; uses Storage; begin Item.Inner.Flags.31 := Tick = 0; end.'
        project = StringProject([source, unit], ['P.mpas', 'Storage.mpas'])
        code, mapping = translate(source, 'P.mpas', target='STM32F767ZI', project_string_storage=project)
        self.assertTrue(mapping['requiresRAMBits'])
        self.assertIn('APCWriteRAMBit(System.LongWord(@Storage.Item.Inner.Flags), 32, 31,', code)
        self.assertIn('System.Ord((Storage.Tick = $0))', code)
        for variant in (source.replace('Flags.31', 'Flags.32'),
                        source.replace('begin', 'var Item: DWord; begin'),
                        source.replace('Flags.31 := Tick = 0', 'Tick := Item.Inner.Flags.31')):
            with self.subTest(variant=variant), self.assertRaisesRegex(CompatibilityError, 'MP022'):
                project = StringProject([variant, unit], ['P.mpas', 'Storage.mpas'])
                translate(variant, 'P.mpas', target='STM32F767ZI', project_string_storage=project)

    def test_h7_nested_dword_assignments_require_ordinary_unambiguous_storage(self):
        support = ('type TInner=record Flags:DWord; end;'
                   ' TOuter=record Inner:TInner; end;')
        source = 'program P;'+support+' var V:TOuter; begin V.Inner.Flags.B31:=1; end.'
        code, mapping = translate(source, target='STM32H743VI')
        self.assertTrue(mapping['requiresRAMBits'])
        self.assertIn('APCWriteRAMBit(System.LongWord(@V.Inner.Flags), 32, 31, $1)', code)
        for variant in (
            source.replace('.B31', '.B32'),
            source.replace('TInner=record', 'TInner=packed record'),
            source.replace('Flags:DWord', 'Flags:Real'),
            source.replace('V:TOuter;', "V:TOuter; section '.apc.sram_d2';"),
            source.replace('V:TOuter;', 'V:TOuter; absolute $24004000;'),
            source.replace('V.Inner.Flags.B31:=1', 'V.Inner.Flags:=V.Inner.Flags.B31'),
        ):
            with self.subTest(variant=variant), self.assertRaisesRegex(CompatibilityError, 'MP022'):
                translate(variant, target='STM32H743VI')

    def test_f767_ram_bit_guard_matches_the_selected_dtcm_layout(self):
        default = render_ram_bits_unit('STM32F767ZI')
        aero = render_ram_bits_unit('STM32F767ZI', dtcm_layout='aero15t')
        self.assertIn('(Address < $2000F000) or (Address > $2000F0F0 - (Width shr 3))', default)
        self.assertIn('(Address < $2000EFFC) or (Address > $2000F5D8 - (Width shr 3))', aero)
        self.assertIn('(Address < $20020000) or (Address > $20080000 - (Width shr 3))', aero)

    def test_cpu_generator_keeps_atomic_bit_band(self):
        f4=render_ram_bits_unit('STM32F401RC');g0=render_ram_bits_unit('STM32G030F6')
        self.assertIn('$22000000',f4);self.assertNotIn('$22000000',g0)
        for source in (f4,g0):
            self.assertIn('Halt(204)',source);self.assertIn('target mismatch',source)
        self.assertIn('strb r1',g0);self.assertIn('strh r1',g0)


if __name__=='__main__':unittest.main()
