"""Verify the explicit GOZ-Shuttle fixed storage profile against the copied declarations."""

import unittest

from audit_shuttle_mainvar import PROJECT, declarations_and_layout
from compat.absolute_ram import bind_absolute_ram
from compat.armbuild import board_sources
from compat.callback_project import Module
from compat.frontend import tokenize
from compat.goz_shuttle_dtcm import PROFILE, RECORD_BYTES, TARGET, WINDOW_END, WINDOW_START, verify_project
from compat.targets import get_target


def module(source, name):
    return Module([token for token in tokenize(source, name) if token.kind not in ('comment', 'space')], name)


def declarations():
    types, _ = declarations_and_layout()
    owner = f'unit uMainVar;\n{types}\nvar MainVar:tMainVar; absolute 0x2000F000;\nimplementation end.'
    raw = (PROJECT / 'uPerf.mpas').read_bytes().decode('cp1251')
    overlays = [line.partition('//')[0].strip() for line in raw.splitlines()
                if 'absolute 0x2000F' in line.partition('//')[0]]
    assert len(overlays) == 18
    overlay_source = "\n".join(overlays)
    aliases = f'unit uPerf;\nvar {overlay_source}\nimplementation end.'
    return owner, aliases


class ShuttleDTCMProfileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.owner, cls.aliases = declarations()

    def verify(self, owner=None, aliases=None, target=TARGET, profile=PROFILE, extra=()):
        return verify_project(profile, target, [module(owner or self.owner, 'uMainVar.mpas'),
                             module(aliases or self.aliases, 'uPerf.mpas'), *extra])

    def test_exact_profile_and_opt_in(self):
        self.assertEqual(self.verify(), 'uMainVar.mpas')
        self.assertIsNone(self.verify(profile=None))
        self.assertEqual((WINDOW_START, WINDOW_END, RECORD_BYTES, RECORD_BYTES // 4),
                         (0x2000F000, 0x2000F424, 1060, 265))

    def test_guard_and_startup_use_the_same_interval(self):
        owner = module(self.owner, 'uMainVar.mpas')
        target = get_target(TARGET)
        for profile, end, size in ((None, 0x2000F0F0, 240), (PROFILE, WINDOW_END, RECORD_BYTES)):
            with self.subTest(profile=profile):
                _, edits, _, clear = bind_absolute_ram(owner.tokens, owner.path, TARGET, dtcm_layout=profile)
                self.assertTrue(clear)
                self.assertTrue(any(f'SizeOf(tMainVar) <> {size}' in value for _, _, value in edits))
                startup, _ = board_sources(target, fixed_dtcm_record=True, dtcm_layout=profile)
                self.assertIn(f'ldr r1, ={WINDOW_START:#010x}\n  ldr r2, ={end:#010x}', startup)
        with self.assertRaisesRegex(ValueError, 'requires a verified record'):
            board_sources(target, dtcm_layout=PROFILE)

    def test_record_type_fields_constants_and_scope(self):
        for owner in (self.owner.replace('OutProg    : DWord', 'OutAgain   : DWord'),
                      self.owner.replace('cMaxStarFound     = 50', 'cMaxStarFound     = 49'),
                      self.owner.replace('absolute 0x2000F000', 'absolute 0x2000F004'),
                      self.owner.replace('MainVar:tMainVar', 'Other:tMainVar'),
                      self.owner.replace('implementation end.', 'implementation var Flag:Byte; absolute 0x2000F003; end.')):
            with self.subTest(owner=owner[-115:]), self.assertRaisesRegex(ValueError, 'DTCM001'):
                self.verify(owner=owner)

    def test_wrong_overlay_width_signedness_address_or_visibility(self):
        for aliases in (self.aliases.replace('absolute 0x2000F018', 'absolute 0x2000F01C'),
                        self.aliases.replace('DWord; absolute 0x2000F018', 'Word; absolute 0x2000F018'),
                        self.aliases.replace('integer; absolute 0x2000F03A', 'word; absolute 0x2000F03A'),
                        self.aliases.replace('0x2000F000+3', '0x2000F000+1'),
                        self.aliases.replace('var MainStatus', 'implementation var MainStatus'),
                        self.aliases.replace('implementation end.', 'Extra:Byte; absolute 0x2000F003; implementation end.')):
            with self.subTest(aliases=aliases[-120:]), self.assertRaisesRegex(ValueError, 'DTCM001'):
                self.verify(aliases=aliases)

    def test_wrong_target_duplicate_owner_and_unrelated_storage(self):
        with self.assertRaisesRegex(ValueError, 'DTCM001.*STM32F767ZI'):
            self.verify(target='STM32F401RC')
        with self.assertRaisesRegex(ValueError, 'DTCM001.*exactly one umainvar'):
            self.verify(extra=(module(self.owner, 'other.mpas'),))
        with self.assertRaisesRegex(ValueError, 'DTCM001.*extra fixed storage'):
            self.verify(extra=(module('unit Unrelated; var Flag:Byte; absolute 0x2000F003; implementation end.',
                                      'unrelated.mpas'),))


if __name__ == '__main__':
    unittest.main()
