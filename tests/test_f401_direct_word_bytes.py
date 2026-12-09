import unittest

from compat.byte_extractors import lower_byte_destinations
from compat.frontend import tokenize, translate
from compat.string_project import StringProject


def lower(source, *, target='STM32F401RC', project=None):
    tokens = [token for token in tokenize(source) if token.kind not in ('space', 'comment')]
    edits, _ = lower_byte_destinations(tokens, '<source>', target=target, project=project)
    for start, end, replacement in sorted(edits, reverse=True):
        source = source[:start] + replacement + source[end:]
    return source


class DirectWordByteStoresTests(unittest.TestCase):
    def test_grouped_words_and_by_reference_integer(self):
        source = """program Probe;
var A, B: Word;
procedure SetBytes(var Value: Integer);
begin Lo(Value) := 1; Hi(Value) := 2; end;
begin Lo(A) := 3; Hi(B) := 4; end."""
        code, _ = translate(source, target='STM32F401RC')
        for destination in ('Value)[0]', 'Value)[1]', 'A)[0]', 'B)[1]'):
            self.assertIn('System.PByte(@' + destination, code)
        self.assertNotIn('MikroByteSlot(', code)

    def test_unproven_destinations_keep_runtime_width_check(self):
        source = 'program Probe; var I: Word; B: Byte; begin Highest(I) := 1; Hi(B) := 2; end.'
        code = lower(source)
        self.assertIn('MikroByteSlot(I, 3)^', code)
        self.assertIn('MikroByteSlot(B, 1)^', code)
        source = 'program Probe; var I: Word; absolute $20000010; begin Lo(I) := 1; end.'
        self.assertIn('MikroByteSlot(I, 0)^', lower(source))
        self.assertIn('MikroByteSlot(I, 0)^', lower(source, target='STM32F767ZI'))

    def test_imported_type_shadow_is_kept_checked(self):
        source = 'program Probe; uses Other; var I: Word; begin Lo(I) := 1; end.'
        other = 'unit Other; type Word = Byte; implementation end.'
        project = StringProject([source, other], ['Probe.mpas', 'Other.mpas'])
        self.assertIn('MikroByteSlot(I, 0)^', lower(source, project=project))
        self.assertIn('MikroByteSlot(I, 0)^', lower(source))
