from pathlib import Path
import tempfile
import unittest
from compat.fixes import plan_fixes,prepare_fixed_sources
from compat.frontend import translate, original_location
from compat.project import read_source

LEGACY = Path(__file__).resolve().parent/'fixtures/legacy/uCRC32.mpas'
CRC16 = Path(__file__).resolve().parent/'fixtures/legacy/uCRC16.mpas'
WINDOW_HAL = Path(__file__).resolve().parents[1]/'legacy-snapshots/autonomy-20261206/GOZ-Window/Ethernet/HAL_STM32F7xx.mpas'


class SourceFixTests(unittest.TestCase):
    def test_exact_fix_preserves_source_map(self):
        source = read_source(LEGACY)[0]
        edits, applied = plan_fixes([LEGACY],[source],['crc32-bounds'])
        generated,mapping = translate(source,extra_edits=edits[LEGACY])
        self.assertIn('if count <> 0 then for',generated)
        self.assertEqual(applied[0]['id'],'crc32-bounds')
        needle = 'lCRC32:=not lCRC32'
        before,after = source.index(needle),generated.index(needle)
        line,column = generated[:after].count('\n')+1,after-generated.rfind('\n',0,after)
        self.assertEqual(original_location(mapping,line,column),
                         (source[:before].count('\n')+1,before-source.rfind('\n',0,before)))

    def test_no_fix_is_implicit(self):
        source=read_source(LEGACY)[0]
        self.assertEqual(plan_fixes([LEGACY],[source],[]),({},[]))
        self.assertNotIn('if count <> 0 then for',translate(source)[0])

    def test_changed_unknown_missing_or_duplicate_fix_fails(self):
        for requested in [['unknown'],['crc32-bounds'],['crc32-bounds','crc32-bounds']]:
            with self.subTest(requested=requested), self.assertRaisesRegex(ValueError,'FIX001'):
                plan_fixes([],[],requested)
        with tempfile.TemporaryDirectory() as temp:
            changed=Path(temp)/'uCRC32.mpas'
            changed.write_bytes(LEGACY.read_bytes()+b' ')
            with self.assertRaisesRegex(ValueError,'FIX001'):
                plan_fixes([changed],[read_source(changed)[0]],['crc32-bounds'])

    def test_crc16_fix_is_pinned_explicit_and_mapped(self):
        source=read_source(CRC16)[0]
        self.assertEqual(plan_fixes([CRC16],[source],[]),({},[]))
        edits,applied=plan_fixes([CRC16],[source],['crc16-word-count'])
        generated,mapping=translate(source,extra_edits=edits[CRC16])
        self.assertEqual(generated.count('if size <> 0 then for'),1)
        self.assertIn('i:LongInt;',generated)
        self.assertIn('(LongInt(size)-1)',generated)
        self.assertIn('i:Integer;',generated)  # The separate Byte-count routine is unchanged.
        needle='crc161:=(crc shr 8)'
        before,after=source.index(needle),generated.index(needle)
        line,column=generated[:after].count('\n')+1,after-generated.rfind('\n',0,after)
        self.assertEqual(original_location(mapping,line,column),
                         (source[:before].count('\n')+1,before-source.rfind('\n',0,before)))
        self.assertEqual(applied[0]['sha256'],'1a3757677a9c8922f48902a772402be20bb2000e3ecc5d213b5384a6da77c072')
        for requested in [['crc16-word-count'],['crc16-word-count','crc16-word-count']]:
            with self.assertRaisesRegex(ValueError,'FIX001'):plan_fixes([],[],requested)
        with tempfile.TemporaryDirectory() as temp:
            changed=Path(temp)/'uCRC16.mpas';changed.write_bytes(CRC16.read_bytes()+b' ')
            with self.assertRaisesRegex(ValueError,'FIX001'):
                plan_fixes([changed],[read_source(changed)[0]],['crc16-word-count'])

    def test_both_pinned_repairs_can_be_selected(self):
        inputs=[LEGACY,CRC16];texts=[read_source(p)[0] for p in inputs]
        edits,applied=plan_fixes(inputs,texts,['crc32-bounds','crc16-word-count'])
        self.assertEqual(set(edits),set(inputs))
        self.assertEqual({a['id'] for a in applied},{'crc32-bounds','crc16-word-count'})

    @unittest.skipUnless(WINDOW_HAL.is_file(),'GOZ-Window snapshot is not installed')
    def test_move_fix_is_pinned_and_preserves_surrounding_source(self):
        source=read_source(WINDOW_HAL)[0]
        self.assertEqual(plan_fixes([WINDOW_HAL],[source],[]),({},[]))
        repaired,remaining,applied=prepare_fixed_sources([WINDOW_HAL],[source],['goz-window-move'])
        self.assertFalse(remaining)
        self.assertEqual(applied[0]['stage'],'before-preprocess')
        self.assertEqual(len(repaired[0]),len(source))
        self.assertEqual(repaired[0].count('if Size=0 then Exit;'),1)
        self.assertEqual(repaired[0].count('  asm'),source.count('  asm')-1)
        original_tail=source.index('Procedure MoveEx (')
        self.assertEqual(repaired[0][original_tail:],source[original_tail:])
        with tempfile.TemporaryDirectory() as temp:
            changed=Path(temp)/WINDOW_HAL.name
            changed.write_bytes(WINDOW_HAL.read_bytes()+b' ')
            with self.assertRaisesRegex(ValueError,'FIX001.*goz-window-move'):
                plan_fixes([changed],[read_source(changed)[0]],['goz-window-move'])

    @unittest.skipUnless(WINDOW_HAL.is_file(),'GOZ-Window snapshot is not installed')
    def test_hal_access_fix_composes_with_move_without_touching_fill(self):
        source=read_source(WINDOW_HAL)[0]
        repaired,remaining,applied=prepare_fixed_sources([WINDOW_HAL],[source],
            ['goz-window-hal-byte-access','goz-window-move'])
        self.assertFalse(remaining)
        self.assertEqual(len(repaired[0]),len(source))
        self.assertEqual(repaired[0].count('  asm'),source.count('  asm')-11)
        self.assertEqual({row['id'] for row in applied},{'goz-window-hal-byte-access','goz-window-move'})
        fill_start=source.index('Procedure FillChar (')
        move_start=source.index('Procedure Move(Src')
        self.assertEqual(repaired[0][fill_start:move_start],source[fill_start:move_start])
        self.assertIn('if Size=0 then Exit;',repaired[0])

    @unittest.skipUnless(WINDOW_HAL.is_file(),'GOZ-Window snapshot is not installed')
    def test_fillchar_fix_is_pinned_and_composes_with_other_hal_fixes(self):
        source=read_source(WINDOW_HAL)[0]
        fixes=['goz-window-hal-byte-access','goz-window-move']
        earlier,_,_=prepare_fixed_sources([WINDOW_HAL],[source],fixes)
        repaired,remaining,applied=prepare_fixed_sources([WINDOW_HAL],[source],fixes+['goz-window-fillchar'])
        self.assertFalse(remaining)
        self.assertEqual(len(repaired[0]),len(source))
        self.assertEqual(repaired[0].count('  asm'),source.count('  asm')-12)
        self.assertEqual(applied[-1]['id'],'goz-window-fillchar')
        before=source.index('Procedure FillChar (')
        after=source.index('Procedure Move(Src')
        self.assertEqual(repaired[0][:before],earlier[0][:before])
        self.assertEqual(repaired[0][after:],earlier[0][after:])
        self.assertIn('if Size=0 then Exit;',repaired[0][before:after])
        with tempfile.TemporaryDirectory() as temp:
            changed=Path(temp)/WINDOW_HAL.name
            changed.write_bytes(WINDOW_HAL.read_bytes()+b' ')
            with self.assertRaisesRegex(ValueError,'FIX001.*goz-window-fillchar'):
                plan_fixes([changed],[read_source(changed)[0]],['goz-window-fillchar'])

    @unittest.skipUnless(WINDOW_HAL.is_file(),'GOZ-Window snapshot is not installed')
    def test_hal_set_fix_keeps_the_signature_and_adjacent_barriers(self):
        source=read_source(WINDOW_HAL)[0]
        repaired,remaining,applied=prepare_fixed_sources([WINDOW_HAL],[source],['goz-window-hal-set'])
        self.assertFalse(remaining)
        self.assertEqual(len(repaired[0]),len(source))
        self.assertEqual(applied[0]['id'],'goz-window-hal-set')
        header=source.rindex('Procedure __Set(Addr , Value : DWord );')
        begin=source.index('  begin',header)
        stop=source.index('Procedure __schedule_barrier();',begin)
        self.assertEqual(repaired[0][:begin],source[:begin])
        self.assertEqual(repaired[0][stop:],source[stop:])
        self.assertEqual(''.join(repaired[0][begin:stop].split()),'beginPLongWord(Addr)^:=Value;end;')
        with tempfile.TemporaryDirectory() as temp:
            changed=Path(temp)/WINDOW_HAL.name
            changed.write_bytes(WINDOW_HAL.read_bytes()+b' ')
            with self.assertRaisesRegex(ValueError,'FIX001.*goz-window-hal-set'):
                plan_fixes([changed],[read_source(changed)[0]],['goz-window-hal-set'])

    @unittest.skipUnless(WINDOW_HAL.is_file(),'GOZ-Window snapshot is not installed')
    def test_moveex_fix_composes_with_move_and_preserves_delay(self):
        source=read_source(WINDOW_HAL)[0]
        earlier,_,_=prepare_fixed_sources([WINDOW_HAL],[source],['goz-window-move'])
        repaired,remaining,applied=prepare_fixed_sources([WINDOW_HAL],[source],['goz-window-move','goz-window-moveex'])
        self.assertFalse(remaining)
        self.assertEqual(len(repaired[0]),len(source))
        self.assertEqual(applied[-1]['id'],'goz-window-moveex')
        header=source.index('Procedure MoveEx ( Src')
        begin=source.index(' begin',header)
        delay=source.index('Procedure Delay_Cycle(Cycle: DWord );',begin)
        self.assertEqual(repaired[0][:begin],earlier[0][:begin])
        self.assertEqual(repaired[0][delay:],source[delay:])
        self.assertIn('if Size=0 then Exit; Inc(TgtBase,TgtOfs);',repaired[0][begin:delay])
        with tempfile.TemporaryDirectory() as temp:
            changed=Path(temp)/WINDOW_HAL.name
            changed.write_bytes(WINDOW_HAL.read_bytes()+b' ')
            with self.assertRaisesRegex(ValueError,'FIX001.*goz-window-moveex'):
                plan_fixes([changed],[read_source(changed)[0]],['goz-window-moveex'])
