"""Bind ordinary public routines to the exact reachable FPC symbol, including overloads."""
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT),str(ROOT/'tests'),str(ROOT/'tmp/testdeps')]
import test_external_contracts as sample
from compat import armbuild
from compat.public_contracts import audit, _link_symbol
from test_mparm_external_contract import digest, read

WORK = ROOT/'build/cc-1441'
MAIN="""program CheckBindings;
uses Storage;
var Results: array[0..4] of DWord;
begin
  Shared:=8;
  Limit:=16;
  Clear;
  Results[0]:=Shared;
  Results[1]:=Limit;
  Results[2]:=SizeOf(Shared);
  Results[3]:=SizeOf(Limit);
  Results[4]:=$600D1441;
  while true do;
end.
"""
PRIVATE="""function Update(Value:Byte):DWord;
begin Result:=DWord(Value)+$0200; end;
"""
PROVIDER=sample.PROVIDER.replace('implementation','implementation\n'+PRIVATE).replace('Shared:=0;', 'Shared:=Update(Byte(7));')


def prepare(folder,target,profile,provider):
    project,old,own=sample.prepare(folder,target,provider)
    sample.write(old,sample.PROVIDER)
    sample.write(project.parent/'CheckBindings.mpas',MAIN)
    out,cmd=sample.command(project,profile,own)
    opts=[cmd[0],'--public-routine=Update',*cmd[1:]]
    return (project,old.name,own,['Update']),out,opts

MIXED="""unit Storage;
var Shared:DWord; Limit:Word;
procedure Apply(B:Byte; W:Word; D:DWord; I:Integer; L:LongInt; C:Char; F:Boolean; P:^Byte);
function PassInteger(V:Integer):Integer;
function PassSigned(V:LongInt):LongInt;
function PassFlag(V:Boolean):Boolean;
function PassByte(V:Byte):Byte;
function PassWord(V:Word):Word;
function PassChar(V:Char):Char;
function PassWide(V:DWord):DWord;
function Peek(P:^Byte):Byte;
implementation
function PassInteger(V:Integer):Integer;
begin Result:=V; end;
function PassSigned(V:LongInt):LongInt;
begin Result:=V; end;
function PassFlag(V:Boolean):Boolean;
begin Result:=V; end;
function PassByte(V:Byte):Byte;
begin Result:=V; end;
function PassWord(V:Word):Word;
begin Result:=V; end;
function PassChar(V:Char):Char;
begin Result:=V; end;
function PassWide(V:DWord):DWord;
begin Result:=V; end;
function Peek(P:^Byte):Byte;
begin Result:=P^; end;
procedure Apply(B:Byte; W:Word; D:DWord; I:Integer; L:LongInt; C:Char; F:Boolean; P:^Byte);
begin
  if PassFlag(F) then begin
    Shared:=PassWide(D)+PassWord(W)+PassByte(B)+Byte(PassChar(C))+Peek(P);
    Limit:=Word(-PassSigned(L)-PassInteger(I));
  end;
end;
end.
"""
MIXED_MAIN=MAIN.replace('var Results','var Cell: Byte; Results').replace('  Clear;',"""  Cell:=99;
  Apply(3,$ABCD,$12340000,-33,-404,Char($E3),true,@Cell);""")
PEER="""unit Peer;
function Invoke(X:Word):DWord;
implementation
function Update(X:Word):DWord;
begin Result:=DWord(X)+$0400;end;
function Invoke(X:Word):DWord;
begin Result:=Update(X);end;
end.
"""
PEER_MAIN=MAIN.replace('uses Storage;','uses Storage, Peer;').replace('  Clear;','  Clear;\n  Shared:=Invoke(11);')
PUBLIC_WORD = 'STORAGE_$$_UPDATE$WORD$$LONGWORD'
PRIVATE_BYTE = 'STORAGE_$$_UPDATE$BYTE$$LONGWORD'
PEER_WORD = 'PEER_$$_UPDATE$WORD$$LONGWORD'
BOTH = MAIN.replace('Clear;', 'Clear;\n  Limit:=Word(Update(Word(13)));')
PEER_BOTH = PEER_MAIN.replace('Shared:=Invoke(11);','Shared:=Invoke(11);\n  Limit:=Word(Update(13));')


def setup_case(folder,target,profile,scenario):
    provider = sample.PROVIDER if scenario.startswith('peer') else PROVIDER
    args,out,opts = prepare(folder,target,profile,provider)
    if scenario.startswith('peer'):
        extra = sample.write(folder/'Peer.mpas',PEER)
        opts[1:1] = ['--unit='+str(extra)]
        sample.write(folder/'CheckBindings.mpas',PEER_BOTH if scenario=='peer-both' else PEER_MAIN)
    elif scenario=='both':
        sample.write(folder/'CheckBindings.mpas',BOTH)
    elif scenario=='mixed':
        sample.write(folder/'CheckBindings.mpas',MIXED_MAIN)
        sample.write(folder/'Storage.mpas',MIXED)
        sample.write(args[2],MIXED)
        opts[1] = '--all-public'
    return args,out,opts


def refused(out,opts,alternative):
    err = sample.build(opts,1)
    assert 'Storage.mpas(4,10) Error: MPARM006' in err,err
    assert PUBLIC_WORD in err and 'found '+alternative in err,err
    assert not (out/'build-result.json').exists()
    for ext in ('.elf','.bin','.hex'):
        assert not (out/('CheckBindings'+ext)).exists()
        assert list(out.glob('CheckBindings'+ext+'.*.invalid'))


class PublicOverloads(unittest.TestCase):
    def setUp(self):
        WORK.mkdir(parents=True,exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.args,self.out,self.opts = prepare(self.root,'STM32F401CC','release',PROVIDER)

    def test_only_private_call_cannot_publish(self):
        refused(self.out,self.opts,PRIVATE_BYTE)

    def test_private_integer_same_width_as_word(self):
        signed = PROVIDER.replace('Value:Byte','Value:Integer').replace('Update(Byte(7))','Update(Integer(7))')
        sample.write(self.args[2],signed)
        refused(self.out,self.opts,'STORAGE_$$_UPDATE$SMALLINT$$LONGWORD')

    def test_both_overloads_require_the_public_one(self):
        sample.write(self.root/'CheckBindings.mpas',BOTH)
        self.assertIn('MPARM005',sample.build(self.opts,0))
        report = read(self.out)['publicContract']
        self.assertEqual(report['linked']['callPaths']['Update'][-1],PUBLIC_WORD)
        self.assertIn(PRIVATE_BYTE,(self.out/'CheckBindings.disasm.txt').read_text('ascii'))

    def test_other_owner_is_not_a_substitute(self):
        _,out,opts = setup_case(self.root,'STM32F401CC','release','peer-only')
        refused(out,opts,PEER_WORD)

    def test_implicit_sibling_collision_in_both_modes(self):
        for file in ('Peer.pas','Peer.mpas'):
            with self.subTest(file=file):
                sibling = sample.write(self.root/file,PEER.replace('unit Peer;',
                    'unit Peer;\nfunction uPdAtE(X:Word):DWord;'))
                opts = [self.opts[0],'--unit='+str(sibling),*self.opts[1:]]
                with self.assertRaisesRegex(ValueError,'Conflicting public CLI declarations') as exc:
                    audit(*self.args,units=[sibling])
                self.assertIn(str(sibling)+'(2,10)',str(exc.exception))
                with patch.object(armbuild,'build') as link:
                    self.assertIn('Conflicting public CLI declarations',sample.build(opts,1))
                    link.assert_not_called()

    def test_two_public_signatures_rejected_before_link(self):
        duplicate = sample.PROVIDER.replace('procedure Clear;', 'function uPdAtE(V:Byte):Word;\nprocedure Clear;',1)
        for path in (self.root/'Storage.mpas',self.args[2]):
            with self.subTest(path=path):
                original = path.read_bytes()
                sample.write(path,duplicate)
                with patch.object(armbuild,'build') as link:
                    err = sample.build(self.opts,1)
                    self.assertIn('duplicate public name',err)
                    self.assertIn(str(path)+'(5,10)',err)
                    link.assert_not_called()
                path.write_bytes(original)

    def test_result_type_and_argument_order(self):
        row = dict(name='Compute',shape=('function',('byte','integer'),'word'))
        self.assertEqual(_link_symbol('Store',row),'STORE_$$_COMPUTE$BYTE$SMALLINT$$WORD')
        for args,result in ((('integer','byte'),'word'),(('byte','integer'),'integer')):
            other = dict(name='Compute',shape=('function',args,result))
            self.assertNotEqual(_link_symbol('Store',other),_link_symbol('Store',row))
        with self.assertRaisesRegex(ValueError,'unverified linker type'):
            _link_symbol('Store',dict(name='Compute',shape=('function',('real',),'word')))

    def test_declared_result_type_mismatch_before_link(self):
        sample.write(self.args[2],sample.PROVIDER.replace('Word): DWord','Word): LongInt'))
        with patch.object(armbuild,'build') as link:
            err = sample.build(self.opts,1)
            self.assertIn('Storage.mpas(4,10) Error: MP028',err)
            self.assertIn('longint',err)
            link.assert_not_called()


def linked():
    from arm_emulator import execute_target
    from compat.targets import get_target
    if not __debug__:
        raise RuntimeError('Assertions required')
    rows = []
    cases = {
        'byte-only':([519,0,4,2],PRIVATE_BYTE),
        'peer-only':([1035,0,4,2],PEER_WORD),
        'both':([532,532,4,2],None),
        'peer-both':([1048,1048,4,2],None),
        'mixed':([0x12340000+0xABCD+3+0xE3+99,404+33,4,2],None),
    }
    for target in ('STM32F401CC','STM32F401RC'):
        for profile in ('debug','release'):
            for scenario,(expected,wrong) in cases.items():
                folder = WORK/'verified'/target/scenario
                args,out,opts = setup_case(folder,target,profile,scenario)
                # Execute the normal control first, never a rejected image.
                cmd = [a for a in opts if not a.startswith('--public-routine=')] if wrong else opts
                assert 'MPARM005' in sample.build(cmd,0)
                data = read(out)
                assert data['target']==target and data['profile']==profile
                assert data['sha256']==digest(out/'CheckBindings.bin')
                code = (out/'CheckBindings.disasm.txt').read_text('ascii')
                values,stats = execute_target(out,'CheckBindings',4,0x600D1441,get_target(target))
                assert values==expected and not stats['mmio'],(scenario,values)
                if wrong:
                    assert 'publicContract' not in data
                    assert re.search(r'\bbl\s+\w+ <'+re.escape(wrong)+'>',code)
                    assert PUBLIC_WORD not in code
                    units = [folder/'Peer.mpas'] if scenario.startswith('peer') else []
                    pin = audit(*args,units=units)['contractSha256']
                    try:
                        audit(*args,units=units,expected=pin,result=out/'build-result.json')
                    except ValueError as exc:
                        assert PUBLIC_WORD in str(exc) and wrong in str(exc),exc
                    else:
                        raise AssertionError('Standalone audit accepted a different symbol')
                    refused(out,opts,wrong)
                    assert any(digest(path)==data['sha256'] for path in out.glob('CheckBindings.bin.*.invalid'))
                    paths = {}
                else:
                    paths = data['publicContract']['linked']['callPaths']
                    if scenario=='mixed':
                        assert len(paths)==9
                        assert paths['Apply'][-1]=='STORAGE_$$_APPLY$BYTE$WORD$LONGWORD$SMALLINT$LONGINT$CHAR$LONGBOOL$PBYTE'
                        for routine,typename in (('PassInteger','SMALLINT'),('PassSigned','LONGINT'),('PassFlag','LONGBOOL'),
                                                 ('PassByte','BYTE'),('PassWord','WORD'),('PassChar','CHAR'),('PassWide','LONGWORD')):
                            assert paths[routine][-1]=='STORAGE_$$_'+routine.upper()+'$'+typename+'$$'+typename
                        assert paths['Peek'][-1]=='STORAGE_$$_PEEK$PBYTE$$BYTE'
                    else:
                        assert paths['Update'][-1]==PUBLIC_WORD
                        alternate = PRIVATE_BYTE if scenario=='both' else PEER_WORD
                        for symbol in (PUBLIC_WORD,alternate):
                            assert re.search(r'\bbl\s+\w+ <'+re.escape(symbol)+'>',code)
                rows.append(dict(target=target,profile=profile,scenario=scenario,values=values,
                                 rejectedSymbol=wrong,callPaths=paths,sha256=data['sha256'],
                                 flash=data['flashBytes'],ram=data['staticRamBytes']))
    (WORK/'verified.json').write_bytes((json.dumps(rows,indent=2)+'\n').encode())
    print('Verified',len(rows),'model runs;',sum(bool(r['rejectedSymbol']) for r in rows),'separate rejections')


if __name__ == '__main__':
    if sys.argv[1:] == ['--link-probe']:
        linked()
    else:
        unittest.main()
