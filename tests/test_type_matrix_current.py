"""Guard the narrow normalization used by the TypeProbe archive check."""
import hashlib
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_type_matrix_current import compare, stamp


class CompilerStampTests(unittest.TestCase):
    flash = 0x08000000
    ram = 0x20000000
    data = b'1234FPC 3.2.2 [2026/12/09] for arm - embedded' + b'2026/12/09'

    def setUp(self):
        self.symbols = dict(_etext=self.flash, _data=self.ram, _edata=self.ram+len(self.data))
        self.symbols['__fpc_ident'] = self.ram+4

    def classify(self, data):
        return compare((data, *stamp(data, self.symbols, self.flash)),
                       hashlib.sha256(self.data).hexdigest(), '2026/12/09')

    def test_only_identification_date_accepted(self):
        self.assertEqual(self.classify(self.data), 'identical')
        fresh = self.data.replace(b'/09', b'/10', 1)
        self.assertEqual(self.classify(fresh), 'compiler-date-only')
        for change in (b'X'+fresh[1:], fresh[:-1]+b'0', fresh.replace(b'3.2.2', b'3.2.3')):
            self.assertEqual(self.classify(change), 'other-differences')

    def test_invalid_stamp(self):
        for bad in (self.data.replace(b'/09', b'/32'), self.data[:-11], self.data[1:]):
            with self.assertRaises(ValueError):
                stamp(bad, self.symbols, self.flash)

    def test_reject_out_of_section(self):
        for symbol, address in (('__fpc_ident', self.ram-1), ('_edata', self.ram+6),
                                ('_etext', self.flash+len(self.data))):
            with self.assertRaises(ValueError):
                stamp(self.data, {**self.symbols, symbol: address}, self.flash)


if __name__ == '__main__':
    unittest.main()
