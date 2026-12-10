import unittest
from compat.frontend import translate,CompatibilityError,original_location
from compat.strings import project_symbols


class RecordStringTests(unittest.TestCase):
    def test_explicit_interface_has_separate_uses_keyword(self):
        for separator in [' ', '\n', '{comment}']:
            source='unit U; interface'+separator+'type T=packed record head:string[8]; end; implementation end.'
            generated,mapping=translate(source)
            self.assertIn('interface uses MikroTypes',generated)
            self.assertNotIn('interfaceuses',generated)
            self.assertEqual(original_location(mapping,1,1),(1,1))

    def test_typed_fields_keep_comments_and_source_positions(self):
        source=("program P; type T=record lead:byte; head:string[8]; tail:word; end; "
                "var a,b:T; begin a {first}.head:='ABC'; b.head:=a.head; "
                "n:=Length(b.head); MissingName:=0; end.")
        generated,mapping=translate(source)
        self.assertIn('head:array[0..8] of System.Byte',generated)
        self.assertIn("MikroStringAssignLiteral(a {first}.head,'ABC')",generated)
        self.assertIn('MikroStringCopy(b.head,a.head)',generated)
        self.assertIn('MikroStringLength(b.head)',generated)
        self.assertEqual(original_location(mapping,1,generated.index('MissingName')+1),
                         (1,source.index('MissingName')+1))

    def test_imported_type_nested_fields_and_aliases(self):
        sources=['unit U; type Text=string[8]; Inner=record head:Text; end; Outer=record packet:Inner; end; implementation end.',
                 "program P; uses U; var a:Outer; begin a.packet.head:='ABC'; n:=Length(a.packet.head)-1; end."]
        routines,strings,aliases,records=project_symbols(sources,with_records=True)
        result=translate(sources[1],project_routines=routines,project_strings=strings,
                         project_string_types=aliases,project_records=records)[0]
        self.assertIn("MikroStringAssignLiteral(a.packet.head,'ABC')",result)
        self.assertIn('MikroStringLastIndex(a.packet.head)',result)
        generated=translate(sources[0],project_string_types=aliases,project_records=records)[0]
        self.assertIn('head:Text',generated)

    def test_literal_index_into_record_array_resolves_nested_char_field(self):
        declarations = ('program P; type THeader=array[1..7] of Char;'
                        ' TPacket=record Head:THeader; end;'
                        ' TBank=record Items:array[1..4] of TPacket; end;'
                        ' var Bank:TBank; Index:Word;')
        source = declarations + "begin Bank.Items[4].Head:='AB'; end."
        code,_ = translate(source)
        self.assertIn("MikroStringAssignLiteral(Bank.Items[4].Head,'AB')",code)
        for index in ('0','5','Index'):
            with self.subTest(index=index),self.assertRaisesRegex(CompatibilityError,'MP016'):
                translate(source.replace('[4]',f'[{index}]'))

    def test_unresolved_access_and_ambiguous_types_fail(self):
        prefix='program P; type T=record head:string[8]; end; '
        for suffix in [
            'var a:array[0..1]of T; begin a[0].head:=a[2].head; end.',
            'var a:array[0..1]of T; i:byte; begin a[0].head:=a[i+1].head; end.',
            'var p:^T; begin p^.head:=p^.head; end.',
            'var p:^T; head:byte; begin p^.head:=p^.head; end.',
            "var a:T; begin with a do head:='ABC'; end.",
            'procedure F(a:T); begin a.head:=a.head; end; begin end.',
            'procedure F(const a:T); begin end; begin end.',
            'var a:T; procedure F(a:byte); begin end; begin end.',
            'var a:T; procedure F; var a:word; begin end; begin end.',
        ]:
            with self.subTest(suffix=suffix),self.assertRaisesRegex(CompatibilityError,'MP016'):
                translate(prefix+suffix)
        sources=['unit U; type T=record head:string[8]; end; implementation end.',
                 'unit V; type T=record head:string[9]; end; implementation end.']
        records=project_symbols(sources,with_records=True)[3]
        self.assertIsNone(records['t'])
        with self.assertRaisesRegex(CompatibilityError,'ambiguous'):
            translate('program P; var a:T; begin a.head:=a.head; end.',project_records=records)

    def test_anonymous_and_compound_fields_still_fail(self):
        for source in [
            'program P; var a:record head:string[8]; end; begin end.',
            'program P; type T=record sub:record head:string[8]; end; end; begin end.',
            'program P; type T=record items:array[0..1]of string[8]; end; begin end.',
            'program P; type T=record case tag:byte of 0:(head:string[8]); 1:(head:string[8]); end; begin end.',
            'program P; type T=record head:string[8]; procedure F; end; begin end.',
        ]:
            with self.subTest(source=source),self.assertRaisesRegex(CompatibilityError,'MP016'):
                translate(source)

    def test_packed_variant_fields_and_nested_variant(self):
        source=("program P; type T=packed record lead:byte; case tag:byte of "
                "0:(head:string[8]); 1:(case byte of 0:(chars:array[1..8]of char); "
                "1:(raw:array[9]of byte)); end; var a:T; begin "
                "a.head:='ABC'; a.chars:='XYZ'; n:=Length(a.head); end.")
        generated=translate(source)[0]
        self.assertIn('packed record',generated)
        self.assertIn('case tag:byte of',generated)
        self.assertIn('head:array[0..8] of System.Byte',generated)
        self.assertIn('chars:array[1..9] of System.Byte',generated)
        self.assertIn("MikroStringAssignLiteral(a.head,'ABC')",generated)
        self.assertIn("MikroStringAssignLiteral(a.chars,'XYZ')",generated)
        self.assertIn('MikroStringLength(a.head)',generated)

    def test_imported_packed_record_and_variant_paths(self):
        sources=['unit U; type Text=string[7]; Inner=packed record wordValue:word; textValue:Text; end; '
                 'Outer=packed record case byte of 0:(packet:Inner); 1:(raw:array[10]of byte); end; implementation end.',
                 "program P; uses U; var a:Outer; begin a.packet.textValue:='OK'; end."]
        routines,strings,aliases,records=project_symbols(sources,with_records=True)
        generated=translate(sources[1],project_routines=routines,project_strings=strings,
                            project_string_types=aliases,project_records=records)[0]
        self.assertIn("MikroStringAssignLiteral(a.packet.textValue,'OK')",generated)

    def test_same_fields_with_different_layout_are_ambiguous(self):
        declarations=['record a:byte; head:string[8]; end',
                      'packed record a:byte; head:string[8]; end',
                      'record head:string[8]; a:byte; end',
                      'record case byte of 0:(a:byte); 1:(head:string[8]); end']
        for other in declarations[1:]:
            sources=['unit U; type T='+declarations[0]+'; implementation end.',
                     'unit V; type T='+other+'; implementation end.']
            with self.subTest(other=other):
                self.assertIsNone(project_symbols(sources,with_records=True)[3]['t'])

    def test_incomplete_or_deep_variants_fail_closed(self):
        for body in ['case byte of', 'case tag:byte of 0:head:string[8]',
                     'case byte of 0:(head:string[8]',
                     'case byte of 0:(head:string[8]); tail:word;',
                     'case byte of 0:('*18+'head:string[8]'+')'*18]:
            with self.subTest(body=body),self.assertRaisesRegex(CompatibilityError,'MP016'):
                translate('program P; type T=packed record prefix:string[2]; '+body+'; end; var a:T; begin a.head:=a.head; end.')

    def test_field_capacities_do_not_follow_bare_field_name(self):
        source=("program P; type Small=record head:string[2]; end; Large=record head:string[8]; end; "
                "var a:Small; b:Large; begin b.head:='long'; a.head:=b.head; end.")
        with self.assertRaisesRegex(CompatibilityError,'capacity'):
            translate(source)

    def test_with_is_guarded_when_project_has_string_records(self):
        source='program P; type T=record n:byte; end; var a:T; begin with a do n:=1; end.'
        self.assertIn('with a do n:=1',translate(source)[0])
        records={'remote':{'head':('string',8)}}
        with self.assertRaisesRegex(CompatibilityError,'WITH needs scoped'):
            translate(source,project_records=records)

    def test_scoped_with_preserves_plain_record_initialization(self):
        source=("program P;type TBytes=array[0..1]of byte;"
                "T=record Value:word;AddressBytes:TBytes;end;"
                "TText=record Head:string[4];end;"
                "const Expected:TBytes=(4,9); A=6;"
                "var Item:T;GlobalText:string[4];LabelRec:TText;"
                "begin GlobalText:='AB';with Item do begin Value:=10*50;AddressBytes:=Expected;Value:=A;end;"
                "LabelRec.Head:=GlobalText;end.")
        generated,_=translate(source)
        self.assertIn('with Item do begin Value:=10*50;AddressBytes:=Expected;Value:=A;end;',generated)
        self.assertIn('MikroStringCopy(LabelRec.Head,GlobalText)',generated)

    def test_scoped_with_rejects_unverified_record_initialization(self):
        prefix=("program P;type R=record Field:word;end; T=record Head:string[4];end;"
                "A=R; U=record case byte of 0:(Field:word);end;"
                "const OtherType:dword=2; var Item:R; AliasItem:A; Variant:U; PointerItem:^R; TextItem:T;")
        for target,statement in (
            ('Item','Missing:=0'),
            ('Item','Field:=4*20000'),
            ('Item','Field:=OtherType'),
            ('Item','Field:=ReadNow()'),
            ('Item','Field:=Field'),
            ('Item','with Item do begin Field:=0;end'),
            ('Variant','Field:=3'),
            ('AliasItem','Field:=3'),
            ('PointerItem^','Field:=3'),
            ('TextItem',"Head:='A'"),
        ):
            source=prefix+f'begin with {target} do begin {statement};end;end.'
            with self.subTest(target=target,statement=statement), self.assertRaisesRegex(CompatibilityError,'WITH needs scoped'):
                translate(source)
        shadow=prefix+'procedure Run(Item:byte);begin with Item do begin Field:=3;end;end;begin end.'
        with self.assertRaisesRegex(CompatibilityError,'unshadowed module variable'):
            translate(shadow)

    def test_record_parameter_can_repeat_a_different_formal_name(self):
        source=("unit U;type T=record Head:string[4];end;PWord=^word;"
                "procedure SetHead(var Config:T);procedure ClearWord(Config:PWord);"
                "implementation procedure SetHead(var Config:T);begin Config.Head:='AB';end;"
                "procedure ClearWord(Config:PWord);begin Config^:=0;end;end.")
        generated,_=translate(source)
        self.assertIn("MikroStringAssignLiteral(Config.Head,'AB')",generated)
        self.assertIn('begin Config^:=0;end;',generated)

    def test_record_formals_require_disjoint_verified_bodies(self):
        prefix='program P;type T=record Head:string[4];end;PWord=^word;'
        for routines in (
            'procedure F(var Config:T;Config:PWord);begin end;',
            'procedure F(var Config:T);var Config:PWord;begin end;',
            'procedure F(var Config:T);procedure G(Config:PWord);begin end;begin end;',
            'procedure F(var Config:T);begin end;procedure G(Config:^word);begin end;',
        ):
            with self.subTest(routines=routines), self.assertRaisesRegex(CompatibilityError,'MP016.*different type'):
                translate(prefix+routines+'begin end.')

    def test_string_field_of_named_pointer_uses_its_direct_record_type(self):
        source=('program P;type T=record Lead:word;Head:string[4];end;PConfig=^T;'
                'var State:T; Count,Value:word; Ptr:^byte;'
                'procedure Write(var Config:T);begin Config.Head:=\'AB\';end;'
                'procedure Inspect(Config:PConfig);begin Count:=Length(Config^.Head);'
                'Value:=Byte(Config^.Head[0]);Ptr:=@Config^.Head;end;'
                'begin Write(State);Inspect(@State);end.')
        generated,_=translate(source)
        self.assertIn("MikroStringAssignLiteral(Config.Head,'AB')",generated)
        self.assertIn('MikroStringLength(Config^.Head)',generated)
        self.assertIn('Byte(Config^.Head[0])',generated)
        self.assertIn('@Config^.Head',generated)

    def test_string_pointer_fields_keep_unverified_access_diagnostic(self):
        prefix=('program P;type T=record Head:string[4];end;PConfig=^T;'
                'TOther=record Head:string[8];end;POther=^TOther;'
                'var Count:word; State:T; Ptr:PConfig;')
        for declarations, body in (
            ('','Count:=Length(PConfig(Ptr)^.Head)'),
            ('','Count:=Length(Ptr^.Missing)'),
            ('procedure Run(Ptr:word);begin Count:=Length(Ptr^.Head);end;','Run(0)'),
            ('procedure Run(Arg:PConfig);begin Count:=Length(Arg^.Head);end;'
             'procedure RunOther(Arg:POther);begin Count:=Length(Arg^.Head);end;','Run(@State)'),
        ):
            with self.subTest(body=body),self.assertRaisesRegex(CompatibilityError,'MP016'):
                translate(prefix+declarations+'begin '+body+';end.')

    def test_same_spelling_does_not_make_a_raw_array_field_a_string(self):
        source=('program P;type TStr=record HostName:string[16];end;'
                'TRawName=array[32]of byte;TOpt=record HostName:TRawName;end;POpt=^TOpt;'
                'TPkt=record Options:TOpt;end;'
                'var State:TStr;RawPkt:TPkt; Count,Value:word;Ptr:^byte;'
                'procedure ReadPacket(Opts:POpt);begin Count:=SizeOf(Opts^.HostName);'
                'Value:=Opts^.HostName[31];Ptr:=@Opts^.HostName;end;'
                "begin State.HostName:='AB';Count:=Length(State.HostName);"
                'ReadPacket(@RawPkt.Options);Count:=SizeOf(RawPkt.Options.HostName);end.')
        generated,_=translate(source)
        self.assertIn('SizeOf(Opts^.HostName)',generated)
        self.assertIn('Value:=Opts^.HostName[31]',generated)
        self.assertIn('Ptr:=@Opts^.HostName',generated)
        self.assertIn('SizeOf(RawPkt.Options.HostName)',generated)
        self.assertIn('MikroStringLength(State.HostName)',generated)

    def test_colliding_raw_member_requires_its_verified_byte_type(self):
        source=('program P;type TStr=record HostName:string[16];end;'
                'TRawName=array[32]of byte;TOpt=record HostName:TRawName;end;POpt=^TOpt;'
                'var State:TStr; RawPkt:TOpt; Count:word;'
                'procedure Inspect(Opts:POpt);begin Count:=SizeOf(Opts^.HostName);end;'
                'begin Inspect(@RawPkt);end.')
        for before,after in (
            ('array[32]of byte','array[32]of word'),
            ('Opts^.HostName','POpt(Opts)^.HostName'),
            ('SizeOf(Opts^.HostName)','Length(Opts^.HostName)'),
        ):
            with self.subTest(after=after),self.assertRaisesRegex(CompatibilityError,'MP016'):
                translate(source.replace(before,after))


if __name__=='__main__':unittest.main()
