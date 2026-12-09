import unittest

from compat.frontend import CompatibilityError, translate


class CharBufferPointerStoreTests(unittest.TestCase):
    def convert(self, body='Buffer[Offset]:=Payload^;', parameter='Payload:^Byte'):
        source = (f'program Probe; var Buffer:array[12] of Char; procedure CopyOne({parameter}); '
                  f'var Offset:Word; begin Offset:=0; {body} end; begin end.')
        return translate(source,target='STM32F767ZI')[0]

    def test_direct_byte_pointer(self):
        code = self.convert()
        self.assertIn('Payload:System.PByte',code)
        self.assertIn('Buffer[Offset]:=Payload^',code)

    def test_unverified_pointers_and_expressions(self):
        for body,parameter in (
            ('Buffer[Offset]:=Payload^;', 'Payload:^Word'),
            ('Buffer[Offset]:=Payload^;', 'var Payload:^Byte'),
            ('Buffer[Offset]:=Payload^+1;', 'Payload:^Byte'),
            ('Buffer[Offset]:=(Payload^);', 'Payload:^Byte'),
            ('Buffer[Offset+1]:=Payload^;', 'Payload:^Byte'),
        ):
            with self.subTest(body=body,parameter=parameter),self.assertRaisesRegex(CompatibilityError,'MP016'):
                self.convert(body,parameter)


    def test_record_field_byte_pointer_and_rejections(self):
        def convert(field='Addr:^Byte', expression='Value.Addr^', extra=''):
            source = (f'program Probe; {extra} type TSample=record {field}; end; '
                      f'var Buffer:array[12] of Char; procedure CopyOne(var Value:TSample); '
                      f'begin Buffer[1]:={expression}; end; begin end.')
            return translate(source,target='STM32F767ZI')[0]

        code = convert()
        self.assertIn('Addr:System.PByte',code)
        self.assertIn('Buffer[1]:=Value.Addr^',code)
        for kwargs in ({'field':'Addr:^Word'}, {'field':'Addr:Byte'}, {'expression':'Value.Addr^+1'},
                       {'field':'Addr:^Byte','extra':'type Byte = Word;'}):
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(CompatibilityError,'MP016'):
                convert(**kwargs)

    def test_direct_load_into_byte_pointer(self):
        code = self.convert('Payload^:=Buffer[Offset];')
        self.assertIn('Payload^:=Buffer[Offset]',code)
        for body,parameter in (
            ('Payload^:=Buffer[Offset];', 'Payload:^Word'),
            ('Payload^:=Buffer[13];', 'Payload:^Byte'),
            ('Payload^:=Buffer[Offset]+1;', 'Payload:^Byte'),
            ('Payload^:=Buffer[Offset+1];', 'Payload:^Byte'),
        ):
            with self.subTest(body=body,parameter=parameter),self.assertRaisesRegex(CompatibilityError,'MP016'):
                self.convert(body,parameter)


if __name__ == '__main__':
    unittest.main()
