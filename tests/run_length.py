"""Verify bounded zero-terminated Length on emitted ARM in both profiles."""
import hashlib
import json
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import apc
from compat.frontend import translate, CompatibilityError
from run_strings import execute
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_LR


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def check_buffer(out,data):
    length=data.find(b'\0')
    reads,writes,entered=[],[],[]
    def configure(cpu,symbols):
        start=next(v for k,v in symbols.items() if k.endswith('_$$_SOURCETEXT'))
        target=next(v for k,v in symbols.items() if k.startswith('MIKROSTRINGS_$$_MIKROSTRINGLENGTH$'))
        active=[]
        def code(uc,pc,size,user):
            if active and pc==active[0]:active.clear()
            if pc==target:
                assert not entered
                entered.append(True)
                uc.mem_write(start,data)
                active.append(uc.reg_read(UC_ARM_REG_LR)&~1)
        def memory(uc,access,address,size,value,user):
            if active and start<=address<start+8:
                if access==UC_MEM_READ:reads.extend(range(address-start,address-start+size))
                elif address<start+len(data):writes.extend(range(address-start,address-start+size))
        cpu.hook_add(UC_HOOK_CODE,code)
        cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory)
    values,cpu,symbols=execute(out,'StringLengthBoundsProbe',2,0x600D0012,
                             expect_halt=length<0,configure=configure)
    assert entered==[True]
    assert not writes
    assert reads==list(range(length+1 if length>=0 else len(data))),reads
    assert values[0]==777
    address=next(v for k,v in symbols.items() if k.endswith('_$$_SOURCETEXT'))
    assert bytes(cpu.mem_read(address,4))==data
    if length<0:
        assert int.from_bytes(cpu.mem_read(symbols['operatingsystem_result'],4),'little')==201
        assert values[1]==0
    else:assert values[1]==length,values
    return {'bufferHex':data.hex(),'result':length if length>=0 else 'Halt(201)',
            'bytesRead':len(reads),'bufferUnchanged':True}


def main():
    oracle=json.loads((ROOT/'reports/length-oracle.json').read_text())
    assert oracle['status']=='passed'
    source=ROOT/'tests/fixtures/StringLengthProbe.mpas'
    reference=oracle['programs'][source.stem]
    assert sha(source)==reference['probeSha256']
    report={'status':'running','hardwareTested':False,'profiles':{},
            'probeSha256':sha(source),'referenceCompilerSha256':oracle['compilerSha256'],
            'compilerSha256':sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe')}
    try:
        arithmetic=ROOT/'tests/fixtures/StringLengthArithmeticProbe.mpas'
        assert sha(arithmetic)==oracle['programs'][arithmetic.stem]['probeSha256']
        try:translate(arithmetic.read_text(),str(arithmetic))
        except CompatibilityError as exc:
            assert 'integer-promotion' in str(exc)
            report['arithmeticRejected']=str(exc)
        else:raise AssertionError('Ambiguous Length arithmetic accepted')
        for profile in ['debug','release']:
            out=ROOT/'build/length-tests'/profile
            built=apc.build(source,[],out,profile)
            values,_,_=execute(out,source.stem,12,0x600D0009)
            assert values==reference['values'],(profile,values)
            bound_out=out/'bounds'
            apc.build(ROOT/'tests/fixtures/StringLengthBoundsProbe.mpas',[],bound_out,profile)
            buffers=[b'\0\xff\xff\xff',b'\xff\0\xff\xff',b'\xff\xff\0\xff',
                     b'\xff\xff\xff\0',b'\xff\xff\xff\xff']
            cases=[check_buffer(bound_out,data) for data in buffers]
            report['profiles'][profile]={'values':values,'matches':12,'buffers':cases,
                                         'flashBytes':built['flashBytes'],'ramBytes':built['staticRamBytes'],
                                         'sha256':built['sha256'],'rtlFingerprint':built['rtlFingerprint']}
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:
        (ROOT/'reports/length-tests.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())
    print('Length: 12 native matches, 5 memory-bound cases per profile; ambiguous arithmetic rejected')


if __name__=='__main__':main()
