"""Guard ordinary byte fields whose root is shadowed in another routine."""
import unittest
from compat.frontend import translate, CompatibilityError, original_location

HEADER = ('program Shadow;\n'
          'type T=record B0:Byte; end; R=record N:Byte; end;\n'
          'var Packet:T; Item:R;\n')
ROUTINE = 'procedure Run; var Packet:DWord;\nbegin Packet:=7; end;\n'
BLOCK = 'with Item do begin N:=3; end; '


class WithShadowTests(unittest.TestCase):
    def test_module_field_outside_another_routines_scalar_scope(self):
        for body in ('Packet.B0:=1;', BLOCK+'Packet.B0:=1;', 'Packet.B0:=1; '+BLOCK):
            for field in ('B0', 'b17'):
                source = (HEADER+ROUTINE+'begin Run; '+body+' end.').replace('B0', field)
                with self.subTest(body=body, field=field):
                    code, mapping = translate(source, 'Shadow.mpas')
                    use = 'Packet.'+field
                    self.assertIn(use, code)
                    column = code.splitlines()[5].index(use)+8
                    self.assertEqual(original_location(mapping, 6, column),
                                     (6, source.splitlines()[5].index(use)+8))

    def test_same_spelling_does_not_authorize_unproved_access(self):
        tail = 'begin Run; '+BLOCK+'Packet.B0:=1; end.'
        for routine, body in (
            (ROUTINE.replace('Packet:=7', 'Packet.B0:=7'), tail),
            (ROUTINE, 'begin with Item do begin Packet.B0:=7; end; end.'),
            (ROUTINE, tail.replace(BLOCK, 'with Item do N:=3; ')),
            (ROUTINE, tail.replace('Packet.B0', 'Packet.B1')),
            (ROUTINE, tail.replace('Packet.B0', 'Missing.B0')),
            (ROUTINE.replace('var Packet:DWord;', 'var Packet:DWord; Packet:Byte;')
                    .replace('Packet:=7', 'Packet.B0:=7'), tail),
            ('procedure Run; var Packet:DWord; procedure Nested; begin end; begin end;\n', tail),
        ):
            with self.subTest(routine=routine, body=body), self.assertRaises(CompatibilityError) as caught:
                translate(HEADER+routine+body, 'Shadow.mpas')
            self.assertEqual(caught.exception.code, 'MP003')

    def test_rejection_points_to_scalar_field(self):
        source = HEADER+ROUTINE.replace('Packet:=7', 'Packet.B0:=7')+'begin Run; end.'
        with self.assertRaises(CompatibilityError) as caught:
            translate(source, 'Shadow.mpas')
        self.assertEqual((caught.exception.code, caught.exception.line, caught.exception.column),
                         ('MP003', 5, 14))


if __name__ == '__main__':
    unittest.main()
