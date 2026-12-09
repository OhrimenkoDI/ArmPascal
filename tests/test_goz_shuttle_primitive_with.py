"""Check the exact GOZ-Shuttle array scopes and rejection of changed ownership."""
import unittest

from audit_goz_shuttle_arpr import FILES, module
from compat.goz_shuttle_primitive_with import constellation_scope, plan, track_init_scope, track_verified_scopes, verify_project, verified_scopes
from compat.project import read_source
from compat.with_scopes import structured_with_end


class ShuttlePrimitiveWithTests(unittest.TestCase):
    def test_scopes_and_target(self):
        texts=[read_source(path)[0] for path in FILES]
        staged=plan(FILES,texts)
        sources=list(map(module,FILES))
        cycle=sources[0]
        scopes=verify_project(sources,[staged],'STM32F767ZI')[cycle.path]
        self.assertEqual(len(scopes),2)
        for start,scope in scopes.items():
            self.assertEqual(structured_with_end(cycle.tokens,cycle.keys,start,scopes),scope.end)
            self.assertIsNone(structured_with_end(cycle.tokens,cycle.keys,start))
            self.assertEqual(len(scope.field_positions),11)
        track=sources[1]
        scopes=verify_project(sources,[staged],'STM32F767ZI')[track.path]
        self.assertEqual([track.tokens[i].line for i in scopes],[176,222,777])
        for start,scope in scopes.items():
            self.assertEqual(structured_with_end(track.tokens,track.keys,start,scopes),scope.end)
            if track.tokens[start].line==777:
                self.assertEqual(len(scope.field_positions),3)
            else:
                self.assertIsNone(structured_with_end(track.tokens,track.keys,start))
                self.assertEqual(len(scope.field_positions),2)
        lighthouse=sources[2]
        scopes=verify_project(sources,[staged],'STM32F767ZI')[lighthouse.path]
        self.assertEqual([lighthouse.tokens[i].line for i in scopes],[171,199,268])
        self.assertEqual([len(s.field_positions) for s in scopes.values()],[5,44,17])
        with self.assertRaisesRegex(ValueError,'FIX001'):
            verify_project(sources,[staged],'STM32F401RC')
        with self.assertRaisesRegex(ValueError,'FIX001'):
            verify_project(sources[:-1],[staged],'STM32F767ZI')
        texts[0] += ' '
        with self.assertRaisesRegex(ValueError,'FIX001'):
            plan(FILES,texts)

    def test_rejects_rebinding_and_changed_width_or_order(self):
        cycle=module(FILES[0])
        scopes=verified_scopes(cycle)
        start=next(iter(scopes))
        cycle.keys[start+3]='1'
        with self.assertRaisesRegex(ValueError,'FIX001'):
            verified_scopes(cycle)

    def test_rejects_rebinding_track_index_or_distance_operand(self):
        for old,new in (('primcount','other'),('len','kspeed')):
            with self.subTest(old=old):
                track=module(FILES[1])
                start,scope=next(iter(track_verified_scopes(track).items()))
                track.keys[track.keys.index(old,start,scope.end)]=new
                with self.assertRaisesRegex(ValueError,'FIX001'):
                    track_verified_scopes(track)

    def test_rejects_rebinding_track_initialization(self):
        track=module(FILES[1])
        scope=track_init_scope(track)
        track.keys[track.keys.index('pt_cosfi',scope.start,scope.end)]='pt_sinfi'
        with self.assertRaisesRegex(ValueError,'FIX001'):
            track_init_scope(track)

    def test_rejects_rebinding_constellation_parser_or_error_check(self):
        for old,new in (('mhextorealhl','mhextobyte'),('er','s')):
            with self.subTest(old=old):
                lighthouse=module(FILES[2])
                scope=constellation_scope(lighthouse)
                lighthouse.keys[lighthouse.keys.index(old,scope.start,scope.end)]=new
                with self.assertRaisesRegex(ValueError,'FIX001'):
                    constellation_scope(lighthouse)


if __name__=='__main__':
    unittest.main()
