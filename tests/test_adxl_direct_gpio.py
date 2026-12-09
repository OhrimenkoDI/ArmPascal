import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from compat import adxl_gpio_f401 as adxl
from compat.frontend import CompatibilityError, tokenize
from compat.sbits import lower_sbits


SOURCE = """unit ADXLProbe;
interface
procedure Tick;
implementation
var
  SDAi: sbit at GPIOA_IDR.4;
  SDAo: sbit at GPIOA_ODR.4;
  SCLo: sbit at GPIOA_ODR.5;
  Sample: DWord;
procedure Tick;
begin
  SDAo := 1;
  SCLo := 0;
  Sample := SDAi;
end;
end.
"""


def lower(source, target, direct=False):
    tokens = [token for token in tokenize(source) if token.kind not in ('space', 'comment')]
    edits, *_ = lower_sbits(tokens, '<test>', target, direct_adxl_gpio=direct)
    for start, end, replacement in sorted(edits, reverse=True):
        source = source[:start] + replacement + source[end:]
    return source


class DirectAdxlGpioTests(unittest.TestCase):
    def test_exact_pins_lower_to_word_accesses(self):
        for target in sorted(adxl.TARGETS):
            code = lower(SOURCE, target, direct=True)
            self.assertIn('System.PLongWord($42400290)^ := $1', code)
            self.assertIn('System.PLongWord($42400294)^ := $0', code)
            self.assertIn('System.PLongWord($42400210)^', code)
            self.assertNotIn('APCWriteGPIOBit(', code)
            self.assertNotIn('APCReadGPIOBit(', code)
        regular = lower(SOURCE, 'STM32F401RC')
        self.assertIn('APCWriteGPIOBit($40020014, 4,', regular)

    def test_unverified_pin_and_input_write_are_rejected(self):
        with self.assertRaisesRegex(ValueError, 'three private F401 ADXL345 pins'):
            lower(SOURCE.replace('GPIOA_ODR.5', 'GPIOA_ODR.6'), 'STM32F401RC', direct=True)
        with self.assertRaisesRegex(CompatibilityError, 'Input register is read-only'):
            lower(SOURCE.replace('Sample := SDAi', 'SDAi := 1'), 'STM32F401RC', direct=True)

    def test_option_requires_one_exact_source_and_supported_cpu(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'uADXL345Soft.mpas'
            path.write_bytes(SOURCE.encode('ascii'))
            with self.assertRaisesRegex(ValueError, 'exactly one unchanged'):
                adxl.plan([path], [SOURCE], [])
            with patch.object(adxl, 'SOURCE_SHA256', hashlib.sha256(path.read_bytes()).hexdigest()):
                applied = []
                adxl.plan([path], [SOURCE], applied)
                self.assertEqual(adxl.source_for_target(applied, 'STM32F401RC'), str(path))
                with self.assertRaisesRegex(ValueError, 'requires STM32F401CC/RC/RE'):
                    adxl.source_for_target(applied, 'STM32F767ZI')
                with self.assertRaisesRegex(ValueError, 'exactly one unchanged'):
                    adxl.plan([path, path], [SOURCE, SOURCE], [])
                with self.assertRaisesRegex(ValueError, 'Source changed'):
                    adxl.plan([path], [SOURCE + ' '], [])
