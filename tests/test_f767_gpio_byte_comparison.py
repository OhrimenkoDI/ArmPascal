import unittest

from compat.frontend import CompatibilityError, translate
from compat.string_project import StringProject


OWNER = 'unit PinBank; var SourcePin:sbit at GPIOD_ODR.15; implementation end.'
PREFIX = ('program Probe; uses PinBank; const Wanted=0; type TInput=record Padding:Word; '
          'Direction:Byte; end; var Frame:TInput; OutputBit:sbit at SourcePin; ')
BODY = 'OutputBit:=(Frame.Direction=Wanted);'


def convert(prefix=PREFIX, body=BODY):
    source = prefix+'begin '+body+' end.'
    paths = ['Probe.mpas', 'PinBank.mpas']
    storage = StringProject([source, OWNER], paths)
    return translate(source, paths[0], target='STM32F767ZI', project_string_storage=storage)[0]


class GPIOByteComparisonTests(unittest.TestCase):
    def test_module_and_var_record_keep_single_ordinal_comparison(self):
        code = convert()
        self.assertIn('APCWriteGPIOBit($40020C14, 15, System.Ord(Frame.Direction = Wanted))',code)
        code = convert(prefix=PREFIX+'procedure Apply(var Operand:TInput); '
                               'begin OutputBit:=(Operand.Direction=1); end;',body='Apply(Frame);')
        self.assertIn('APCWriteGPIOBit($40020C14, 15, System.Ord(Operand.Direction = 1))',code)

    def test_no_general_boolean_or_other_storage_access(self):
        for before, after in (('Direction:Byte','Direction:Short'), ('Direction:Byte','Direction:Word'),
                              ('=record','=packed record'), ('Frame:TInput;', 'Frame:TInput; volatile;'),
                              ('Frame:TInput;', 'Frame:TInput; absolute $2000F000;'),
                              ('OutputBit:sbit at SourcePin', 'OutputBit:sbit at GPIOD_ODR.15')):
            with self.subTest(after=after), self.assertRaisesRegex(CompatibilityError,'MP022'):
                convert(prefix=PREFIX.replace(before,after))
        for body in ('OutputBit:=(Frame.Direction=2);', 'OutputBit:=(Frame.Direction<>Wanted);',
                     'OutputBit:=(Frame^.Direction=Wanted);', 'OutputBit:=(Frame.Direction=Fetch());',
                     'OutputBit:=(Frame.Direction=Wanted) and Ready;'):
            with self.subTest(body=body), self.assertRaisesRegex(CompatibilityError,'MP022'):
                convert(body=body)
        with self.assertRaisesRegex(CompatibilityError,'MP022'):
            convert(prefix=PREFIX+'procedure Apply(const Operand:TInput); '
                                  'begin OutputBit:=(Operand.Direction=1); end;',body='Apply(Frame);')

    def test_proven_constant_must_be_visible_and_not_storage(self):
        with self.assertRaisesRegex(CompatibilityError,'MP022'):
            convert(prefix=PREFIX.replace('const Wanted=0; ','').replace('var Frame:TInput;', 'var Wanted:Byte; Frame:TInput;'))
        with self.assertRaisesRegex(CompatibilityError,'MP022'):
            convert(prefix=PREFIX.replace('Wanted=0','Wanted=2'))


if __name__ == '__main__':
    unittest.main()
