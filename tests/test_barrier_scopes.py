"""Only supported inline barriers may contain an END within a scalar scope."""
import unittest
from compat.frontend import translate, CompatibilityError


class BarrierScopes(unittest.TestCase):
    def generate(self, body):
        source = f"""program P;
procedure Fence(A:DWord);
var P1:^Byte;
begin
  if A<>0 then begin asm
    {body}
  end; P1:=A; end;
end;
function Ready:Boolean;
begin Result:=LOCK2_bit=0; end;
begin end."""
        return translate(source, 'P.mpas', target='STM32H743VI',
                         libraries=('flash-registers-h743',))[0]

    def test_scope_and_following_function(self):
        for body in ('dmb', 'dsb\n isb','ISB;'):
            with self.subTest(body=body):
                code = self.generate(body)
                self.assertIn('P1:=System.PByte(A);',code)
                self.assertIn('__APCVolatileLoad32',code)

    def test_reject_other_asm(self):
        for body in ('dsb isb','dsb sy','mov r0,r1','dsb\n mov r0,r1',''):
            with self.subTest(body=body):
                with self.assertRaises(CompatibilityError) as error:
                    self.generate(body)
                self.assertEqual(error.exception.code, 'MP022')
