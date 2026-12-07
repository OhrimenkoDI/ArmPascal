import unittest
from compat.frontend import translate, CompatibilityError


class WithScopeTests(unittest.TestCase):
    def test_explicit_pointer_with_rejected_even_without_strings(self):
        sources=[
            'program P;type R=record N:byte;end;var P:^R;begin with P^ do begin N:=1;end;end.',
            'program P;begin with GetPointer()^ do begin end;end.',
            'program P;begin with (P)^ do begin end;end.',
            'program P;begin with A[P^] do begin end;end.',
            'program P;begin with A, P^ do begin end;end.',
        ]
        for source in sources:
            with self.subTest(source=source),self.assertRaisesRegex(CompatibilityError,'MP021'):
                translate(source)

    def test_scalar_with_and_pointer_use_in_body_remain_unchanged(self):
        source='program P;type R=record N:byte;end;var A:R;P:^byte;begin with A do begin N:=P^;end;end.'
        generated,_=translate(source)
        self.assertIn('with A do begin N:=P^;end',generated)

    def test_original_caret_location(self):
        source='program P;\nbegin\n  with Ptr {target}\n    ^ do begin end;end.'
        with self.assertRaises(CompatibilityError) as caught:translate(source)
        self.assertEqual((caught.exception.code,caught.exception.line,caught.exception.column),('MP021',4,5))


if __name__=='__main__':unittest.main()
