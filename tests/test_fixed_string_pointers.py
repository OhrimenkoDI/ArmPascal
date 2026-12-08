import unittest

from compat.frontend import CompatibilityError, translate


SOURCE = (
    'program P;type HostText=string[16];PHostText=^HostText;'
    'TConfig=record HostName:HostText;end;'
    'const Frozen:HostText=(65,0);'
    'var LocalHost,OtherHost:HostText;Config:TConfig;Small:string[4];'
    'procedure Upper(Source,Target:PHostText);var I:integer; C:byte;'
    'begin for I:=0 to SizeOf(HostText)-1 do begin C:=Source^[I];'
    'if (97<=C) and (C<=122) then C:=C-32;Target^[I]:=C;end;end;'
    'begin Upper(@LocalHost,@OtherHost);Upper(@Config.HostName,@LocalHost);end.'
)


class FixedStringPointerTests(unittest.TestCase):
    def test_bounds_and_record_member_addresses(self):
        generated,_ = translate(SOURCE)
        self.assertIn('HostText=array[0..16] of System.Byte;PHostText=^HostText;',generated)
        self.assertIn('C:=Source^[I];',generated)
        self.assertIn('Target^[I]:=C;',generated)
        self.assertIn('Upper(@Config.HostName,@LocalHost)',generated)

    def test_rejects_unproven_pointers_indices_and_arguments(self):
        for before, after in (
            ('SizeOf(HostText)-1','SizeOf(HostText)'),
            ('Source^[I]','Source^[I+1]'),
            ('C:=Source^[I]','C:=Byte(Source^[I])'),
            ('C:=Source^[I]','Item.C:=Source^[I]'),
            ('C:=C-32','I:=0'),
            ('C:=C-32','Escape(Source)'),
            ('C:=C-32','Upper(@LocalHost,@OtherHost)'),
            ('Target^[I]:=C','Target^[I+1]:=C'),
            ('Target^[I]:=C','Item.Target^[I]:=C'),
            ('I:integer','I:byte'),
            ('C:byte','C:word'),
            ('procedure Upper(Source','procedure Upper(var Source'),
            ('Upper(@LocalHost,@OtherHost)','Upper(@LocalHost,@Small)'),
            ('Upper(@LocalHost,@OtherHost)','Upper(@LocalHost,@Frozen)'),
            ('Upper(@LocalHost,@OtherHost)','Save(@Upper)'),
        ):
            with self.subTest(after=after),self.assertRaisesRegex(CompatibilityError,'MP016'):
                translate(SOURCE.replace(before,after))


if __name__=='__main__':
    unittest.main()
