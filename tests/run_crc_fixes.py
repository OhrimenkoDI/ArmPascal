"""Exercise opt-in CRC repair with runtime inputs and memory-access observations."""
from pathlib import Path
import hashlib
import json
import struct
import sys
import zlib

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import apc
from run_strings import execute
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_LR


def run_case(out,count,enabled,capacity=8):
    halt = capacity < 8 or (enabled and count > 4)
    reads,writes,entered = [],[],[]
    def configure(cpu,symbols):
        def find(suffix):
            found=[v for k,v in symbols.items() if k.endswith('_$$_'+suffix)]
            assert len(found)==1,(suffix,found)
            return found[0]
        payload,dest=find('PAYLOAD'),find('OUTPUTTEXT')
        target=next(v for k,v in symbols.items() if k.startswith('UCRC32_$$_CALCCRC32ST$'))
        active=[]
        def code(uc,pc,length,user):
            if active and pc==active[0]:active.clear()
            if pc==target:
                entered.append(True)
                active.append(uc.reg_read(UC_ARM_REG_LR)&~1)
        injected=[]
        def memory(uc,access,address,length,value,user):
            if not active:return
            if access==UC_MEM_READ and payload<=address<payload+4:reads.append(length)
            if access!=UC_MEM_READ and dest<=address<dest+capacity+1:writes.append(length)
        # Use the start of the caller after unit initialization by intercepting
        # the first store of 'Z' into OutputText; subsequent code only fills text.
        def initialize(uc,access,address,length,value,user):
            if not injected and address==dest and value==ord('Z'):
                uc.mem_write(find('COUNT'),struct.pack('<H',count))
                uc.mem_write(find('ENABLED'),struct.pack('<I',0xffffffff if enabled else 0))
                injected.append(True)
        cpu.hook_add(UC_HOOK_CODE,code)
        cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,memory)
        cpu.hook_add(UC_HOOK_MEM_WRITE,initialize)
    values,cpu,symbols=execute(out,'CrcSafetyProbe',9,0x600D0010,expect_halt=halt,configure=configure)
    assert entered==[True],entered
    dest=next(v for k,v in symbols.items() if k.endswith('_$$_OUTPUTTEXT'))
    if halt:
        assert not reads and not writes,(reads,writes)
        assert bytes(cpu.mem_read(dest,capacity+1))==b'Z'*capacity+b'\0'
        assert int.from_bytes(cpu.mem_read(symbols['operatingsystem_result'],4),'little')==201
        answer='Halt(201) before input reads/output writes'
    else:
        expected=f'{zlib.crc32(bytes([0,255,128,1])[:count]):08X}' if enabled else 'FFFFFFFF'
        assert bytes(values)==expected.encode()+b'\0',values
        assert sum(reads)==(count if enabled else 0),(count,reads)
        answer=expected
    return {'count':count,'enabled':enabled,'outputCapacity':capacity,'result':answer,
            'inputBytesRead':sum(reads),'outputBytesWritten':sum(writes)}


def main():
    legacy=ROOT/'tests/fixtures/legacy/uCRC32.mpas'
    before=legacy.read_bytes()
    source=ROOT/'tests/fixtures/CrcSafetyProbe.mpas'
    report={'status':'running','hardwareTested':False,'fix':'crc32-bounds','legacySha256':hashlib.sha256(before).hexdigest(),'profiles':{}}
    try:
        for profile in ['debug','release']:
            out=ROOT/'build/crc-fixes'/profile
            built=apc.build(source,[legacy],out,profile,fixes=['crc32-bounds'])
            assert built['sourceFixes'][0]['id']=='crc32-bounds'
            cases=[run_case(out,count,enabled) for count,enabled in
                   [(0,True),(1,True),(3,True),(4,True),(5,True),(65535,True),(65535,False),(0,False)]]
            small=ROOT/'build/crc-fixes/short-output.mpas'
            text=source.read_text().replace('OutputText:string[8]','OutputText:string[2]').replace("'ZZZZZZZZ'","'ZZ'")
            small.write_bytes(text.replace('\n','\r\n').encode())
            small_out=out/'small'
            apc.build(small,[legacy],small_out,profile,fixes=['crc32-bounds'])
            cases.append(run_case(small_out,1,True,2))
            cases.append(run_case(small_out,65535,False,2))
            normal=ROOT/'tests/fixtures/LegacyCrcProbe.mpas'
            comparison=[]
            for label,fixes in [('original',[]),('fixed',['crc32-bounds'])]:
                directory=out/label
                apc.build(normal,[legacy],directory,profile,fixes=fixes)
                comparison.append(execute(directory,'LegacyCrcProbe',38,0x600D0004)[0])
            assert comparison[0]==comparison[1]
            report['profiles'][profile]={'cases':cases,'unchangedLegacyObservations':38,
                                         'flashBytes':built['flashBytes'],'ramBytes':built['staticRamBytes']}
        changed=ROOT/'build/crc-fixes/changed/uCRC32.mpas';changed.parent.mkdir(exist_ok=True)
        changed.write_bytes(before+b' ')
        try:apc.build(source,[changed],out,profile,fixes=['crc32-bounds'])
        except ValueError as exc:assert 'FIX001' in str(exc)
        else:raise AssertionError('Changed source unexpectedly accepted')
        assert not (out/'build-result.json').exists()
        assert legacy.read_bytes()==before
        report['changedSourceRejected']=True
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:
        (ROOT/'reports/crc-fix-tests.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())
    print(json.dumps(report,indent=2))


if __name__=='__main__':main()
