import unittest

from compat.frontend import translate
from compat.string_project import StringProject


class RealWordCastTests(unittest.TestCase):
    def test_only_resolved_real_expressions_are_lowered(self):
        source = '''program P;
var X: Real; W: Word; I: Integer; D: Extended;
begin
  W:=Word(-X*1023.0+0.5);
  W:=Word(I);
  W:=Word(D);
  W:=System.Word(I);
end.'''
        code, _ = translate(source, target='STM32H743VI')
        self.assertIn('MikroCompat.MikroSingleToWord(-X*System.Single(1023.0)+System.Single(0.5))', code)
        for unchanged in ('Word(I)', 'Word(D)', 'System.Word(I)'):
            self.assertIn(unchanged, code)

    def test_public_record_fields_are_checked_for_each_cast(self):
        owner = ("unit Payload; type TInput=record Value:Real; Wide:Extended; end; "
                 "TFrame=record Reading:TInput; end; var Frame:TFrame; implementation end.")
        caller = ("program P; uses Payload; var Output:Word; begin "
                  "Output:=Word(Frame.Reading.Value*27.77777778); "
                  "Output:=Word(Frame.Reading.Wide*27.77777778); end.")
        project = StringProject([owner, caller], ['Payload.mpas', 'P.mpas'])
        code, _ = translate(caller, 'P.mpas', target='STM32H743VI', project_string_storage=project)
        self.assertIn('MikroSingleToWord(Frame.Reading.Value*System.Single(27.77777778))', code)
        self.assertIn('Word(Frame.Reading.Wide*27.77777778)', code)

    def test_local_real_function_and_named_constant_in_casts(self):
        source = ("program P; const Offset=1.0; var X:Real; B:Byte; W:Word; "
                  "function Scale(A,B:Real):Real; begin Result:=A*B; end; "
                  "begin B:=Byte(Scale(X,2.0)); W:=Word(Scale(X,2.0)+Offset); end.")
        code = translate(source, target='STM32H743VI')[0]
        self.assertIn('System.Byte(MikroCompat.MikroSingleToWord(Scale(X,2.0)))', code)
        self.assertIn('MikroSingleToWord(Scale(X,2.0)+System.Single(Offset))', code)

    def test_visible_routine_named_word_is_preserved(self):
        source = 'program P; uses Custom; var X: Real; begin Word(X); end.'
        custom = ('unit Custom; procedure Word(X: Real); implementation '
                  'procedure Word(X: Real); begin end; end.')
        project = StringProject([source, custom], ['P.mpas', 'Custom.mpas'])
        code, _ = translate(source, 'P.mpas', target='STM32H743VI', project_string_storage=project)
        self.assertIn('Word(X)', code)
        self.assertNotIn('MikroSingleToWord', code)
