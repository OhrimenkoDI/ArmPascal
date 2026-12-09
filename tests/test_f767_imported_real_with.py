import unittest

from compat.frontend import CompatibilityError, translate
from compat.string_project import StringProject


OWNER = ('unit ViewStore; type TPosition = record PosX,PosY,PosCos,PosSin:Real; end; '
         'var View:TPosition; implementation end.')
INPUTS = 'unit ViewInputs; var InX,InY,StepX,StepY,InCos,InSin:Real; implementation end.'
BODY = 'PosX:=InX+StepX; PosY:=InY+StepX; PosCos:=InCos; PosSin:=InSin;'
SOURCE = ('program Probe; uses ViewStore, ViewInputs; type TTag = record Text:string[4]; end; '
          'var Tag:TTag; begin with View do begin '+BODY+' end; end.')


def convert(source=SOURCE, units=(OWNER, INPUTS)):
    paths = ['Probe.mpas', *(f'Unit{index}.mpas' for index in range(len(units)))]
    storage = StringProject([source, *units], paths)
    return translate(source, paths[0], target='STM32F767ZI', project_string_storage=storage)[0]


class ImportedRealWithTests(unittest.TestCase):
    def test_exact_field_and_formula_are_preserved(self):
        self.assertIn('with View do begin '+BODY+' end;', convert())

    def test_reject_ambiguous_closed_and_dynamic_record_ownership(self):
        for source, units in (
            (SOURCE.replace('ViewInputs;', 'ViewInputs, Other;'),
             (OWNER, INPUTS, 'unit Other; var View:Real; implementation end.')),
            (SOURCE.replace('ViewStore, ', 'Other, '),
             (OWNER, INPUTS, 'unit Other; uses ViewStore; implementation end.')),
            (SOURCE.replace('with View', 'with View[0]'), (OWNER, INPUTS)),
            (SOURCE.replace('with View', 'with View^'), (OWNER, INPUTS)),
            (SOURCE, (OWNER.replace('var View:TPosition; implementation','implementation var View:TPosition;'), INPUTS)),
            (SOURCE, (OWNER.replace('= record', '= packed record'), INPUTS)),
            (SOURCE, (OWNER.replace('View:TPosition;', 'View:TPosition; absolute $2000F000;'), INPUTS)),
        ):
            with self.subTest(source=source,units=units), self.assertRaisesRegex(CompatibilityError,'MP01[6]|MP021'):
                convert(source, units)

    def test_reject_unproven_operands_and_target_fields(self):
        for before, after in (('InY+StepX','InY*StepX'), ('InY+StepX','ReadReal()'),
                              ('PosY:=','PosX:='), ('PosY:=','OtherField:='),
                              ('InY+StepX','InY+PosX'), ('PosCos:=InCos;','')):
            with self.subTest(before=before,after=after), self.assertRaisesRegex(CompatibilityError,'MP016.*WITH'):
                convert(SOURCE.replace(before,after))
        for inputs in (
            INPUTS.replace('InX,InY,','InX:LongInt; InY,'),
            INPUTS.replace(':Real;', ':Real; volatile;'),
            INPUTS.replace(':Real;', ':Real; absolute $2000F000;'),
            INPUTS.replace('var ', 'implementation var ').replace('; implementation end.', '; end.'),
        ):
            with self.subTest(inputs=inputs), self.assertRaisesRegex(CompatibilityError,'MP016.*WITH'):
                convert(units=(OWNER,inputs))
        with self.assertRaisesRegex(CompatibilityError,'MP016.*WITH'):
            convert(SOURCE.replace('var Tag:TTag;', 'var Tag:TTag; StepX:Real;'))


if __name__ == '__main__':
    unittest.main()
