import unittest
from compat.frontend import translate,CompatibilityError,original_location


class MemoryCopyTests(unittest.TestCase):
    def test_direct_call_and_source_map(self):
        source='program P;var src,dst:dword;begin memcpy(@dst,@src,4);Missing:=0;end.'
        result,mapping=translate(source)
        self.assertIn('MikroMemcpy(@dst,@src,4)',result)
        self.assertEqual(original_location(mapping,1,result.index('Missing')+1),(1,source.index('Missing')+1))


    def test_dma_alignment_is_scoped_to_a_single_buffer_declaration(self):
        template = (
            'program P; var {buffers} Following:Byte; '
            'procedure Send(Source:^Byte; Count:DWord); begin '
            'memcpy(@Tx,Source,Count); DMA2_S7M0AR:=@Tx; DMA2_S7NDTR:=Count; '
            'end; begin end.'
        )
        for buffers, expected in (
            ('Rx:array[16] of Char; Tx:array[16] of Char;', 1),
            ('Rx,Tx:array[16] of Char;', 0),
        ):
            with self.subTest(buffers=buffers):
                code, _ = translate(template.format(buffers=buffers), target='STM32F401RC',
                                    libraries=('dma-config-f401', 'dma-buffers-f401'))
                self.assertIn('APCCopyDMA2Buffer', code)
                self.assertEqual(code.count('{$codealign varmin=4}'), expected)
                if expected:
                    self.assertIn('Tx: {$push}{$codealign varmin=4}', code)
                    self.assertIn('Following {$pop}:Byte', code)

    def test_reserved_routine_and_qualified_calls_fail(self):
        for source in ['program P;procedure memcpy;begin end;begin end.',
                       'program P;begin U.memcpy(a,b,1);end.',
                       'program P;begin p:=@memcpy;end.']:
            with self.subTest(source=source),self.assertRaisesRegex(CompatibilityError,'MP013'):translate(source)


if __name__=='__main__':unittest.main()
