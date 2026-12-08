import unittest

from compat.frontend import CompatibilityError, translate
from compat.string_project import StringProject


OWNER = "unit StringsUnit; const MessageText='AB'+#0+'CD'; implementation end."


class NamedLiteralLengthTests(unittest.TestCase):
    def translate_project(self, source, owner=OWNER):
        paths = ['StringsUnit.mpas', 'Probe.mpas']
        context = StringProject([owner, source], paths)
        return tuple(translate(text, path, project_string_storage=context)[0]
                     for text, path in zip((owner, source), paths))

    def test_used_export_preserves_nul_terminated_flash_bytes(self):
        owner, caller = self.translate_project(
            'program Probe; uses StringsUnit; var N:word; P:^byte; '
            'begin N:=Length(MessageText); P:=@MessageText; end.')
        self.assertIn('array[0..4] of System.Byte =(65,66,67,68,0)', owner)
        self.assertIn('N:=MikroStringLength(MessageText)', caller)
        self.assertIn('P:=@MessageText', caller)

    def test_local_request_and_comment_preservation(self):
        code, _ = translate("program Probe; const Text='AB'+{saved}#0+'CD'; "
                            'var N:word; begin N:=Length(Text); end.')
        self.assertIn('(65,66,67,68,0){saved}', code)
        self.assertIn('MikroStringLength(Text)', code)

    def test_unrelated_literals_keep_their_forms(self):
        owner = "unit StringsUnit; const MessageText='ABCD'; implementation end."
        source = 'program Probe; uses StringsUnit; begin end.'
        context = StringProject([owner, source], ['StringsUnit.mpas', 'Probe.mpas'])
        with self.assertRaisesRegex(CompatibilityError, 'MP001'):
            translate(owner, 'StringsUnit.mpas', project_string_storage=context)

    def test_missing_import_or_unverified_arguments_fail(self):
        for source in (
            'program Probe; var N:word; begin N:=Length(MessageText); end.',
            'program Probe; uses StringsUnit; var N:word; begin N:=Length(StringsUnit.MessageText); end.',
            "program Probe; uses StringsUnit; var N:word; begin N:=Length(MessageText+'E'); end.",
            "program Probe; const Text=''; var N:word; begin N:=Length(Text); end.",
            "program Probe; const Text='Q'; var N:word; begin N:=Length(Text); end.",
        ):
            with self.subTest(source=source), self.assertRaisesRegex(CompatibilityError, 'MP016'):
                context = StringProject([OWNER, source], ['StringsUnit.mpas', 'Probe.mpas'])
                translate(source, 'Probe.mpas', project_string_storage=context)

    def test_shadowed_names_are_not_resolved_by_text_alone(self):
        for declaration in ('var MessageText:string[6];', 'type T=(MessageText,Other);'):
            source = ('program Probe; uses StringsUnit; var N:word; procedure Shadow; '
                      + declaration + ' begin N:=Length(MessageText); end; '
                      'begin N:=Length(MessageText); end.')
            with self.subTest(declaration=declaration), self.assertRaisesRegex(CompatibilityError, 'shadowed'):
                self.translate_project(source)

    def test_readonly_and_existing_typed_policy(self):
        with self.assertRaisesRegex(CompatibilityError, 'read-only'):
            self.translate_project('program Probe; uses StringsUnit; var N:word; '
                                   'begin N:=Length(MessageText); MessageText[1]:=0; end.')
        with self.assertRaisesRegex(CompatibilityError, 'MP016'):
            translate("program Probe; const Text:string[4]='AB'+#0; begin end.")


if __name__ == '__main__':
    unittest.main()
