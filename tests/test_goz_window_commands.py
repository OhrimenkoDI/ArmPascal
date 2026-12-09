"""Check that prefix folding is explicit, source-pinned and branch-preserving."""

import unittest

from build_goz_window import SNAPSHOT
from compat import goz_window_commands as commands
from compat.fixes import prepare_fixed_sources
from compat.project import build_inputs,read_source


class GoZWindowCommandTests(unittest.TestCase):
    def test_exact_edits_preserve_crc_and_command_bodies(self):
        paths,_,_,_ = build_inputs(SNAPSHOT/'GOZWindow.mppar')
        texts = [read_source(path)[0] for path in paths]
        prepared,remaining,applied = prepare_fixed_sources(paths,texts,[commands.FIX])
        self.assertEqual(len(applied),1)
        self.assertEqual(applied[0]['stage'],'before-preprocess')
        self.assertFalse(remaining)
        index, = (i for i,path in enumerate(paths) if path.name=='uTranslate.mpas')
        for i in range(len(paths)):
            if i!=index:
                self.assertEqual(texts[i],prepared[i])
        old,new = texts[index],prepared[index]
        self.assertEqual([len(line) for line in old.splitlines()],[len(line) for line in new.splitlines()])
        self.assertEqual(new.count('GozWindowCommand('),1)
        self.assertGreater(new.index('GozWindowCommand('),new.index('if not TestAllStr('))
        self.assertFalse(commands.CALL.search(new))
        original = list(commands.CALL.finditer(old))
        for i,prefix in enumerate(commands.EXPECTED,1):
            self.assertEqual(original[i-1][2],prefix)
            self.assertEqual(new.count(f'CmdId={i} '),1)
        crc_after = old.index('  case LenArh of')
        self.assertEqual(old[old.index('  result:=0xFF'):crc_after],new[new.index('  result:=0xFF'):crc_after])
        suffix = 'end; // case'
        self.assertEqual(old[old.index(suffix):],new[new.index(suffix):])
        changed = texts.copy()
        changed[index] = old.replace('GETLDP','GETLDO')
        with self.assertRaisesRegex(ValueError,'exact archived uTranslate'):
            prepare_fixed_sources(paths,changed,[commands.FIX])

    def test_option_pair_requires_complete_w7_project(self):
        _,_,_,project = build_inputs(SNAPSHOT/'GOZWindow.mppar')
        project['additionalSources']=[]
        fix,libraries = [{'id':commands.FIX}],[commands.LIBRARY]
        commands.verify_build(fix,libraries,'STM32F767ZI',{'w7'},project)
        commands.verify_build([],[],'STM32F401RC',set(),None)
        for args in ((fix,[],'STM32F767ZI',{'w7'},project),
                     (fix,libraries,'STM32H743VI',{'w7'},project),
                     (fix,libraries,'STM32F767ZI',{'w8'},project),
                     (fix,libraries,'STM32F767ZI',{'w7'},None),
                     (fix,libraries,'STM32F767ZI',{'w7'},{**project,'sources':project['sources'][:-1]})):
            with self.subTest(args=args[:4]),self.assertRaisesRegex(ValueError,'FIX001'):
                commands.verify_build(*args)


if __name__=='__main__':
    unittest.main()
