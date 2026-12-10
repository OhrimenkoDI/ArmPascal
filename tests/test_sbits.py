import unittest
from compat.frontend import translate,CompatibilityError,compiler_location


def convert(body,decl='var Led:sbit at GPIOA_ODR.2;Key:sbit at GPIOA_IDR.B1;',target='STM32F401RC'):
    return translate('program P;'+decl+'begin '+body+' end.',target=target)


class SBitLoweringTests(unittest.TestCase):
    def test_h7_named_input_is_read_only_and_compares_in_a_boolean_result(self):
        target = 'STM32H743VI'
        source = ("program P; function PollInput: Boolean; "
                  "begin Result := ID4_GPIOD_IDR_bit=1; end; begin end.")
        code = translate(source,target=target)[0]
        self.assertIn('APCReadGPIOBit($58020C10, 4) = $1',code)
        with self.assertRaisesRegex(CompatibilityError,'MP022.*read-only'):
            translate("program P; begin ID4_GPIOD_IDR_bit:=1; end.",target=target)
        with self.assertRaisesRegex(CompatibilityError,'MP022'):
            translate(source.replace('PollInput: Boolean','PollInput: Word'),target=target)
        code = translate("program P; var ID4_GPIOD_IDR_bit, OutputValue: Byte; "
                         "begin OutputValue:=ID4_GPIOD_IDR_bit;end.",target=target)[0]
        self.assertNotIn('APCReadGPIOBit',code)

    def test_direct_gpio_read_can_return_a_byte(self):
        source = ("program P; var InputBit:sbit at GPIOB_IDR.B5; "
                  "function ReadPin():Byte; begin Result:=InputBit; end; begin end.")
        code = translate(source,target='STM32H743VI')[0]
        self.assertIn('Result:=APCReadGPIOBit($58020410, 5)',code)
        for old,new in ((':Byte;',':Word;'), ('InputBit; end','InputBit+1; end'),
                        ('program P;', 'program P; type Byte=Word;')):
            with self.subTest(new=new),self.assertRaisesRegex(CompatibilityError,'MP022'):
                translate(source.replace(old,new),target='STM32H743VI')

    def test_reads_writes_and_not(self):
        code,m=convert('Led:=not (Key);X:=Key+Led;X:=not byte(Key);if Key=1 then Led:=0 else Led:=1;',
            'var Led:sbit at GPIOA_ODR.2;Key:sbit at GPIOA_IDR.B1;X:dword;')
        self.assertTrue(m['requiresGPIO']);self.assertIn('APCGPIO;',code)
        self.assertNotIn('sbit',code);self.assertIn('xor 1',code);self.assertIn('and 255',code)
        self.assertIn('APCWriteGPIOBit($40020014, 2,',code)

    def test_chained_bitwise_operators_preserve_operand_order(self):
        declarations = ('var Led:sbit at GPIOA_ODR.2;Key:sbit at GPIOA_IDR.1;'
                        'Other:sbit at GPIOA_IDR.3;Third:sbit at GPIOA_IDR.4;')
        source = 'Led:=Key or Other xor Third and Key;'
        code,_ = convert(source,declarations)
        expected = ('((APCReadGPIOBit($40020010, 1) or APCReadGPIOBit($40020010, 3)) xor '
                    '(APCReadGPIOBit($40020010, 4) and APCReadGPIOBit($40020010, 1)))')
        self.assertIn(expected,code)
        with self.assertRaisesRegex(CompatibilityError,'MP022.*Only bitwise'):
            convert('Led:=Key or Other or Byte(Third);',declarations)

    def test_direct_boolean_literals_use_one_bit(self):
        code,_ = convert('Led:=True; Led:=False;')
        self.assertIn('APCWriteGPIOBit($40020014, 2, $1)',code)
        self.assertIn('APCWriteGPIOBit($40020014, 2, $0)',code)
        with self.assertRaisesRegex(CompatibilityError,'MP022'):
            convert('Led:=True;', 'const True=3; var Led:sbit at GPIOA_ODR.2;')

    def test_empty_var_sections_and_comments(self):
        code,_=convert('Led:=1;','var Led: {keep comment} sbit at GPIOA_ODR.2;')
        self.assertNotIn('var ',code.lower());self.assertIn('{keep comment}',code)
        code,_=convert('Led:=1;','var Led:sbit at GPIOA_ODR.2;var Value:byte;')
        self.assertEqual(code.lower().count('var '),1)
        code,_=translate('unit U;procedure Init;var Led:sbit at GPIOA_ODR.2;implementation procedure Init;begin Led:=1;end;end.',target='STM32F401RC')
        self.assertNotIn('var ',code.lower());self.assertIn('interface',code)

    def test_unsupported_contexts_rejected(self):
        for body in ['Key:=1;','Inc(Led);','Sink(Led);','X:=SizeOf(Led);','for Led:=0 to 1 do X:=0;',
            'for X:=Key to 1 do Led:=0;','if Key then Led:=1;','if (Key=0) and X then X:=1;',
            'X:=not (Key or Led);','Led:=not X;','X:=Key+X;','X:=Key*Led;','X:=Key shl 1;',
            'X:=Foo(Key);','Led:=Foo();','Led:=-1;','X:=not word(Key);','X:=@Led;',
            'X:=Led[0];','case Key of 0:X:=1;end;','A[Foo()]:=Key;','X:=Key=1;',
            'Led:=2;','Led:=($FFFFFFFF);','Led:=byte(255);']:
            with self.subTest(body=body),self.assertRaises(CompatibilityError) as c:
                convert(body,'var Led:sbit at GPIOA_ODR.2;Key:sbit at GPIOA_IDR.B1;X:dword;A:array[0..3]of dword;')
            self.assertEqual(c.exception.code,'MP022')

    def test_bare_if_predicates_for_named_ram_bits(self):
        decl='var Storage:DWord; Flag:sbit at Storage.3; X:DWord;'
        code,mapping=convert('if Flag then X:=1; if not Flag then X:=0;',decl,target='STM32F767ZI')
        read='APCReadRAMBit(System.PtrUInt(@Storage), 32, 3)'
        self.assertIn(f'if ({read} <> 0) then',code)
        self.assertIn(f'if ({read} = 0) then',code)
        self.assertEqual(code.count(read),2)
        self.assertTrue(mapping['requiresRAMBits'])
        self.assertFalse(mapping['requiresGPIO'])

    def test_instruction_suffixes_keep_assembly_diagnostics(self):
        source = ('program P;\nprocedure Earlier;\n'
                  'begin asm NOP end; end;\n'
                  'procedure LoadReal;\n'
                  'begin asm { end } VLDR.32 S0,[R0]; VSTR.32 S0,[R1] end; end;\n'
                  'begin end.')
        with self.assertRaises(CompatibilityError) as error:
            translate(source,target='STM32F767ZI')
        self.assertEqual((error.exception.code,error.exception.line,error.exception.column),('MP009',3,7))

    def test_bit_candidate_after_assembly_is_still_checked(self):
        source = ('program P;\nvar RawWord:DWord;\nbegin\n'
                  '  asm DMB end;\n  RawWord.32:=1;\nend.')
        with self.assertRaises(CompatibilityError) as error:
            translate(source,target='STM32F767ZI')
        self.assertEqual((error.exception.code,error.exception.line),('MP022',5))
        self.assertIn('exceeds the declared storage width',error.exception.message)

    def test_bare_predicate_keeps_other_bindings_and_expression_shapes_guarded(self):
        decl='var Storage:DWord; Flag:sbit at Storage.3; X:DWord;'
        for statement in ('while Flag do X:=0;', 'repeat X:=0; until not Flag;',
                          'if not (Flag) then X:=0;', 'if not not Flag then X:=0;',
                          'if Flag or Flag then X:=0;', 'if not Byte(Flag) then X:=0;',
                          'if not Storage.B3 then X:=0;'):
            with self.subTest(statement=statement),self.assertRaisesRegex(CompatibilityError,'MP022'):
                convert(statement,decl,target='STM32F767ZI')
        for statement in ('if Key then Led:=0;', 'if not Key then Led:=0;'):
            with self.subTest(statement=statement),self.assertRaisesRegex(CompatibilityError,'MP022'):
                convert(statement)

    def test_eager_predicates_and_raw_boolean_guard(self):
        code,_=convert('if ((Key=0) and (Led=1)) or (Key=1) then X:=1;',
            'var Led:sbit at GPIOA_ODR.2;Key:sbit at GPIOA_IDR.B1;X:dword;')
        self.assertIn('System.LongWord',code);self.assertEqual(code.count('<> 0'),2)
        self.assertNotIn('{$B+',code)
        for expression in ['(Key=0) and Flag','Flag or (Key=0)',
                           '(Key=0) = (Led=1)','(Key=0) + (Led=1)',
                           '(Key=0) and Flag()','(Key=0) and true']:
            with self.subTest(expression=expression),self.assertRaises(CompatibilityError) as c:
                convert('if '+expression+' then X:=1;',
                    'var Led:sbit at GPIOA_ODR.2;Key:sbit at GPIOA_IDR.B1;X:dword;Flag:boolean;')
            self.assertEqual(c.exception.code,'MP022')

    def test_scalar_write_and_side_effect_free_array(self):
        code,_=convert('Led:=Payload;A[Index+1]:=Key;while Key=0 do Inc(Index);',
            'var Led:sbit at GPIOA_ODR.2;Key:sbit at GPIOA_IDR.B1;Payload:byte;Index:word;A:array[0..3]of dword;')
        self.assertIn('2, Payload)',code);self.assertIn('A[Index+1]:=APCRead',code)

    def test_default_guard_reserved_names_and_original_map(self):
        with self.assertRaises(CompatibilityError) as c:convert('Led:=1;',target=None)
        self.assertEqual(c.exception.code,'MP003')
        for text in ['program APCGPIO;begin end.','program P;var APCReadGPIOBit:byte;begin end.']:
            with self.assertRaises(CompatibilityError):translate(text,target='STM32F401RC')
        source='program P;\nvar Led:sbit at GPIOA_ODR.2;\nbegin\n  Led:=1;\nend.'
        code,m=translate(source,target='STM32F401RC');offset=code.index('APCWriteGPIOBit')
        row=code[:offset].count('\n')+1;column=len(code[:offset].rsplit('\n',1)[-1])+1
        self.assertEqual(compiler_location(m,row,column),(4,3))


if __name__=='__main__':unittest.main()
