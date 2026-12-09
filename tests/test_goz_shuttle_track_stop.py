"""Pin the unordered Real32 option and reject changed control flow."""

import unittest

from audit_goz_shuttle_arpr import FILES, module
from compat import goz_shuttle_track_stop as stop
from compat.project import read_source


class ShuttleTrackStopTests(unittest.TestCase):
    def test_pinned_source_and_target(self):
        path = FILES[1]
        text, _ = read_source(path)
        plan = stop.plan([path],[text])
        self.assertEqual(stop.source_for_target([plan],'STM32F767ZI'),str(path))
        self.assertIsNone(stop.source_for_target([],'STM32F767ZI'))
        with self.assertRaisesRegex(ValueError,'FIX001'):
            stop.source_for_target([plan],'STM32F401RC')
        with self.assertRaisesRegex(ValueError,'FIX001'):
            stop.plan([path],[text+' '])

    def test_exact_standalone_branch_and_assignments(self):
        track = module(FILES[1])
        first, = (i for i in range(len(track.keys)) if track.keys[i:i+len(stop.PREDICATE)]==stop.PREDICATE)
        last = first+len(stop.PREDICATE)

        def fail(_index, message):
            raise ValueError(message)

        edits = stop.stop_edits(track,first,last,'ReadFlag','TimerDubFlag',fail)
        self.assertEqual(len(edits),3)
        self.assertEqual(edits[-1][:2],(track.tokens[first-1].start,track.tokens[last-1].end))
        for index,replacement in ((first-2,'else'), (last+4,'1.0'), (first+3,'0.01')):
            with self.subTest(index=index):
                original = track.keys[index]
                track.keys[index] = replacement
                with self.assertRaisesRegex(ValueError,'TrackFind stop requires'):
                    stop.stop_edits(track,first,last,'ReadFlag','TimerDubFlag',fail)
                track.keys[index] = original


if __name__=='__main__':
    unittest.main()
