from pathlib import Path
import tempfile
import unittest

from compat.callback_project import Module
from compat.fixes import prepare_fixed_sources
from compat.frontend import CompatibilityError, tokenize
from compat.goz_window_compile_with import FIX, G2T_FIX, SHUTTLE_FIX, TARGET, verify_project
from compat.includes import IncludeResolver
from compat.preprocessor import preprocess, source_location
from compat.project import read_source
from compat.records import plain_with_fields
from compat.with_scopes import structured_with_end


ROOT = Path(__file__).resolve().parents[1]
LEGACY = ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Window'
INCLUDE = ROOT/'legacy-snapshots/include-dependencies/2a0aa9370b00a96b'
PATHS = tuple(LEGACY/path for path in ('Compile/uCompile.mpas','VarConst/uMainVar.mpas',
                                      'Libs/uLibProc.mpas','Compile/uMessage.mpas'))


def module(text,path):
    return Module([token for token in tokenize(text,path) if token.kind not in ('comment','space')],path)


@unittest.skipUnless(all(path.is_file() for path in PATHS),'GOZ-Window snapshot is not installed')
class IndexedCompileWithTests(unittest.TestCase):
    def setUp(self):
        self.texts = [read_source(path)[0] for path in PATHS]
        prepared, _, self.applied = prepare_fixed_sources(PATHS,self.texts,(FIX,))
        self.assertEqual(prepared,self.texts)
        compiler_source,_ = preprocess(prepared[0],str(PATHS[0]),(),
                                       include_loader=IncludeResolver({PATHS[0].parent},(INCLUDE,)))
        self.compiled_source = compiler_source
        self.modules = [module(text,str(path)) for path,text in zip(PATHS,[compiler_source,*prepared[1:]])]

    def test_exact_program_array_and_field_positions(self):
        unit = self.modules[0]
        approved = verify_project(self.modules,self.applied,TARGET)[unit.path]
        self.assertEqual(unit.keys[approved.start:approved.start+3],['with','arprograms','['])
        self.assertEqual(unit.keys[approved.end],'end')
        fields = [token.text.lower() for token in unit.tokens if token.start in approved.field_positions]
        self.assertEqual(fields,['commanddw','commanddw','arlongint','commanddw','arreal'])
        self.assertEqual(structured_with_end(unit.tokens,unit.keys,approved.start,approved),approved.end)
        self.assertIsNone(structured_with_end(unit.tokens,unit.keys,approved.start))
        with self.assertRaisesRegex(CompatibilityError,'MP016'):
            plain_with_fields(unit.tokens,unit.keys,unit.path,(),{},(approved.start,))
        self.assertEqual(plain_with_fields(unit.tokens,unit.keys,unit.path,(),{},(approved.start,),
                                          approved_with=approved),approved.field_positions)

    def test_changed_files_and_target_are_rejected(self):
        with self.assertRaisesRegex(ValueError,'FIX001.*requires STM32F767ZI'):
            verify_project(self.modules,self.applied,'STM32H743VI')
        for index in (0,1):
            with tempfile.TemporaryDirectory() as temp:
                candidate = Path(temp)/PATHS[index].name
                candidate.write_bytes(PATHS[index].read_bytes()+b' ')
                paths = list(PATHS)
                texts = list(self.texts)
                paths[index] = candidate
                texts[index] = read_source(candidate)[0]
                with self.subTest(path=PATHS[index].name), self.assertRaisesRegex(ValueError,'FIX001.*unchanged'):
                    prepare_fixed_sources(paths,texts,(FIX,))

    def test_changed_active_body_and_competing_owner_remain_diagnostic(self):
        changed = self.compiled_source.replace('with arPrograms[mainvar.CompileState.ProgCount]',
                                               'with arPrograms[mainvar.CompileState.ProgPointer]',1)
        self.assertNotEqual(changed,self.compiled_source)
        with self.assertRaisesRegex(ValueError,'FIX001.*proven indexed WITH'):
            verify_project([module(changed,str(PATHS[0])),*self.modules[1:]],self.applied,TARGET)
        sibling = module('unit uMessage; var MainVar:DWord; implementation end.',str(PATHS[-1]))
        with self.assertRaisesRegex(ValueError,'FIX001.*umessage conflicts'):
            verify_project([*self.modules[:-1],sibling],self.applied,TARGET)


class ShuttleCompileWithTests(unittest.TestCase):
    def test_exact_source_pair_and_common_body(self):
        root=ROOT/'legacy-snapshots/autonomy-20261206/GOZ-Shuttle'
        paths=tuple(root/path for path in ('Compile/uCompile.mpas','VarConst/uMainVar.mpas',
                                              'Libs/uLibProc.mpas','Compile/uMessage.mpas'))
        texts=[read_source(path)[0] for path in paths]
        prepared,_,applied=prepare_fixed_sources(paths,texts,(SHUTTLE_FIX,))
        compiler,mapping=preprocess(prepared[0],str(paths[0]),(),include_loader=IncludeResolver({paths[0].parent},(INCLUDE,)))
        modules=[module(text,str(path)) for path,text in zip(paths,[compiler,*prepared[1:]])]
        approval=verify_project(modules,applied,TARGET)[str(paths[0])]
        self.assertEqual(len(approval.field_positions),5)
        token=modules[0].tokens[approval.start]
        self.assertEqual(source_location(mapping,token.line,token.column)[1],73)
        with self.assertRaisesRegex(ValueError,'FIX001.*unchanged'):
            prepare_fixed_sources(paths,texts,(FIX,))

class G2TCompileWithTests(unittest.TestCase):
    def test_exact_g2t_source_pair_and_scope(self):
        root=ROOT/'legacy-snapshots/autonomy-20261206/GOZ-G2T'
        paths=tuple(root/path for path in ('Compile/uCompile.mpas','VarConst/uMainVar.mpas',
                                           'Libs/uLibProc.mpas','Compile/uMessage.mpas'))
        if not all(path.is_file() for path in paths):
            self.skipTest('GOZ-G2T snapshot is not installed')
        texts=[read_source(path)[0] for path in paths]
        prepared,remaining,applied=prepare_fixed_sources(paths,texts,(G2T_FIX,))
        self.assertFalse(remaining)
        compiler,mapping=preprocess(prepared[0],str(paths[0]),(),
                                    include_loader=IncludeResolver({paths[0].parent},(INCLUDE,)))
        modules=[module(text,str(path)) for path,text in zip(paths,[compiler,*prepared[1:]],strict=True)]
        approval=verify_project(modules,applied,TARGET)[str(paths[0])]
        self.assertEqual(len(approval.field_positions),5)
        token=modules[0].tokens[approval.start]
        self.assertEqual(source_location(mapping,token.line,token.column)[1],68)
        with self.assertRaisesRegex(ValueError,'FIX001.*goz-shuttle-compile-with'):
            prepare_fixed_sources(paths,texts,(SHUTTLE_FIX,))
