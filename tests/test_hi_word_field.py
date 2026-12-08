import unittest
from compat.byte_extractors import lower_byte_destinations
from compat.frontend import CompatibilityError, tokenize, translate


class WordFieldByteTests(unittest.TestCase):
    def test_local_record_and_read_expression(self):
        source=('program P; type TPayload=record a, value, b:Word; end; '
                'procedure Update; var r:TPayload; v:Word; '
                'begin Hi(r.value):=Lo(v); Lo(r.value):=Hi(v); v:=Hi(r.value); end; begin end.')
        code,_=translate(source)
        self.assertIn('MikroByteSlot(r.value, 1)^:=MikroLo32(v)',code)
        self.assertIn('MikroByteSlot(r.value, 0)^:=MikroHi32(v)',code)
        self.assertIn('v:=MikroHi32(r.value)',code)

    def test_rejects_unproven_layouts_and_destinations(self):
        for declaration,call in (
                ('type TPayload=record v:DWord; end; var r:TPayload;', 'Hi(r.v)'),
                ('type TPayload=packed record v:Word; end; var r:TPayload;', 'Hi(r.v)'),
                ('type TPayload=record case k:Byte of 0:(v:Word); end; var r:TPayload;', 'Hi(r.v)'),
                ('type TPayload=record v:Word; end; var r:TPayload; absolute 0x20000000;', 'Hi(r.v)'),
                ('type TPayload=record v:Word; end; var r:^TPayload;', 'Hi(r^.v)'),
                ('type TPayload=record v:Word; end; var r:array[0..1] of TPayload;', 'Hi(r[0].v)'),
                ('type Word=Byte; TPayload=record v:Word; end; var r:TPayload;', 'Hi(r.v)'),
                ('type TPayload=record v:Word; end; var r:TPayload;', 'Higher(r.v)')):
            with self.subTest(call=call,declaration=declaration),self.assertRaisesRegex(CompatibilityError,'MP040'):
                source='program P; '+declaration+' begin '+call+':=42; end.'
                tokens=[t for t in tokenize(source) if t.kind not in ('comment','space')]
                lower_byte_destinations(tokens,'<probe>')


if __name__ == '__main__':
    unittest.main()
