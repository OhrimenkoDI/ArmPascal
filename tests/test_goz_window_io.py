"""Check which projects can select the fixed W7 I/O implementation."""
import unittest

from compat import goz_window_io as app


class GoZWindowIoTests(unittest.TestCase):
    def test_require_the_fix_and_library_together_for_w7(self):
        fixes=[{'id':app.FIX}]
        app.verify(fixes,(app.LIBRARY,),'STM32F767ZI',{'w7','w3d'})
        app.verify([],(),'STM32F401RC',set())
        for check in (
            (fixes,(),'STM32F767ZI',{'w7'}),
            ([],(app.LIBRARY,),'STM32F767ZI',{'w7'}),
            (fixes,(app.LIBRARY,),'STM32F401RC',{'w7'}),
            (fixes,(app.LIBRARY,),'STM32F767ZI',{'w17'}),
            (fixes,(app.LIBRARY,),'STM32F767ZI',{'w7','w17'}),
        ):
            with self.subTest(check=check),self.assertRaisesRegex(ValueError,'FIX001'):
                app.verify(*check)


if __name__=='__main__':
    unittest.main()
