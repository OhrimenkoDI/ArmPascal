"""Allow the verified labeled module and keep ambiguous aliases diagnostic."""
import unittest

from compat.frontend import CompatibilityError, translate
from compat.string_project import StringProject


OWNER = 'unit Flags; var AllBits:DWord; Flag:sbit at AllBits.6; implementation end.'
SOURCE = """unit Driver;
uses Flags;
procedure SetFlag;
implementation
procedure Jump;
label Done;
begin goto Done; Done: end;
procedure SetFlag;
begin Flag:=1; end;
end."""


def convert(source=SOURCE, *, verified=True):
    paths=('Driver.mpas','Flags.mpas')
    project=StringProject([source,OWNER],paths)
    return translate(source,paths[0],target='STM32F767ZI',project_string_storage=project,
                     shuttle_fixed_sbits=verified)[0]


class LabeledImportedBitTests(unittest.TestCase):
    def test_scoped_named_label_and_bit_store(self):
        code=convert()
        self.assertIn('{$GOTO ON}',code)
        self.assertIn('APCWriteRAMBit',code)
        self.assertIn('Flags.AllBits',code)

    def test_reject_incomplete_or_conflicting_labels(self):
        for source in (SOURCE.replace('Done','Flag'),
                       SOURCE.replace('goto Done','goto Missing'), SOURCE.replace('Done','200')):
            with self.subTest(source=source), self.assertRaisesRegex(CompatibilityError,'MP022'):
                convert(source)
        with self.assertRaisesRegex(CompatibilityError,'MP013'):
            convert(SOURCE.replace('Done','APCRAMBits'))
        with self.assertRaisesRegex(CompatibilityError,'MP022'):
            convert(verified=False)


if __name__=='__main__':
    unittest.main()
