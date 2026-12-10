import unittest

from compat.frontend import translate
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

    def test_local_and_public_shadowing(self):
        declaration = 'procedure MemSet(P:Pointer; Value:Word; Count:DWord);'
        source = 'program P;'+declaration+'begin end;begin MemSet(nil,1,2);end.'
        self.assertNotIn('MikroCompat.MikroMemSet', translate(source)[0])
        unit = 'unit U;'+declaration+'implementation '+declaration+'begin end;end.'
        source = 'program P;uses U;begin MemSet(nil,1,2);end.'
        project = StringProject([unit, source], ['U.mpas', 'P.mpas'])
        self.assertNotIn('MikroCompat.MikroMemSet',
                         translate(source, project_string_storage=project)[0])
