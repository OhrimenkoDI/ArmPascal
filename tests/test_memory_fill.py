import unittest

from compat.frontend import CompatibilityError, translate
from compat.string_project import StringProject


class MemoryFillTests(unittest.TestCase):
    def test_direct_and_caret_destinations(self):
        source = ('program P;var A:array[0..3] of byte;begin '
                  'memset(^byte(@A), 0, SizeOf(A)); memset(@A[0], 1, 2);end.')
        out, _ = translate(source)
        self.assertIn('MikroCompat.MikroMemSet(System.PByte(@A), 0, SizeOf(A))', out)
        self.assertIn('MikroCompat.MikroMemSet(@A[0], 1, 2)', out)

    def test_memcpy_cast_applies_to_both_pointer_arguments(self):
        source = ('program P;var A,B:array[0..3] of Byte;begin '
                  'memcpy(^{note}Byte(@A), ^Byte(@B[1]), 2);end.')
        out, _ = translate(source)
        self.assertIn('MikroMemcpy({note}System.PByte(@A), System.PByte(@B[1]), 2)', out)

    def test_byte_pointer_assignment_requires_matching_local_storage(self):
        source = ('program P;var A:DWord;procedure Q;var Ref:^Byte;'
                  'begin Ref:=^{address}Byte(@A);Ref^:=23;end;begin Q;end.')
        out, _ = translate(source, target='STM32H743VI')
        self.assertIn('Ref:={address}System.PByte(@A)', out)
        for variant in (source.replace('Ref:^Byte', 'Ref:^Word'), source.replace('Byte(@A)', 'Byte(123)'),
                        source.replace('program P;', 'program P;uses Missing;')):
            with self.subTest(source=variant), self.assertRaisesRegex(CompatibilityError, 'MP007'):
                translate(variant, target='STM32H743VI')

    def test_local_and_public_shadowing(self):
        declaration = 'procedure MemSet(P:Pointer; Value:Word; Count:DWord);'
        source = 'program P;'+declaration+'begin end;begin MemSet(nil,1,2);end.'
        self.assertNotIn('MikroCompat.MikroMemSet', translate(source)[0])
        unit = 'unit U;'+declaration+'implementation '+declaration+'begin end;end.'
        source = 'program P;uses U;begin MemSet(nil,1,2);end.'
        project = StringProject([unit, source], ['U.mpas', 'P.mpas'])
        self.assertNotIn('MikroCompat.MikroMemSet',
                         translate(source, project_string_storage=project)[0])
