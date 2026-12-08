import unittest
from compat.frontend import translate,tokenize,original_location,CompatibilityError
from compat.preprocessor import preprocess

class CommentModeTests(unittest.TestCase):
    def test_preamble_and_mode_reset(self):
        for header in ('program P;begin end.','unit P;implementation end.',
                       'unit P;interface implementation end.'):
            source='{ outer { ignored }\r\n'+header
            code,mapping=translate(source)
            self.assertTrue(code.startswith('{$modeswitch nestedcomments-} '))
            self.assertEqual(code.count('{$modeswitch nestedcomments-}'),2)
            self.assertIn('{$mode objfpc}{$modeswitch nestedcomments-}',code)
            self.assertIn('{ outer { ignored }',code)
            index=code.index('P;');line=code[:index].count('\n')+1
            column=index-code.rfind('\n',0,index)
            self.assertEqual(original_location(mapping,line,column),(2,9 if header.startswith('program') else 6))

    def test_comments_remain_opaque_and_original(self):
        for comment in ('{ outer { ignored }','(* outer (* ignored *)',
                        '{ outer (* ignored }','(* outer { ignored *)',
                        '{ ignored {$fatal hidden }','// {$fatal hidden }'):
            source='program P;\n'+comment+'\nbegin end.'
            code,_=translate(source)
            self.assertIn(comment,code)
            significant=[t.text for t in tokenize(source) if t.kind not in ('comment','space')]
            self.assertEqual(significant,['program','P',';','begin','end','.'])

    def test_directives_and_errors_not_hidden(self):
        with self.assertRaises(CompatibilityError) as exc:
            translate('{ outer { ignored }\nprogram P;\n{$mode objfpc}\nbegin end.')
        self.assertEqual((exc.exception.code,exc.exception.line),('MP011',3))
        with self.assertRaises(CompatibilityError) as exc:
            translate('program P;\n{ never closes\nbegin end.')
        self.assertEqual((exc.exception.code,exc.exception.line),('LEX001',2))

    def test_preprocessor_uses_same_comment_boundary(self):
        source='{ ignored {$define HIDDEN }\nprogram P;\n{$ifdef HIDDEN}asm{$else}begin end.{$endif}'
        prepared,info=preprocess(source,'case.mpas',())
        self.assertNotIn('hidden',info['finalLocalFlags'])
        code,_=translate(prepared)
        self.assertIn('begin end.',code)
        self.assertNotIn('asm',code)

if __name__=='__main__':unittest.main()
