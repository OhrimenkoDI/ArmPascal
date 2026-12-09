"""Verify direct-address DMA1 stop lowering, width, ordering and timeout."""
import argparse
import json
from pathlib import Path
import re
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import apc
from compat.dma1_config import LIBRARY
from compat.frontend import CompatibilityError
from compat.rtl import sha
from compat.targets import get_target
from run_dma_config import alias, observe, write


ROOT=apc.ROOT
WORK=ROOT/'build/f401-dma1-direct-stop'
TARGET=get_target('STM32F401RC')
NAME='DMA1StopProbe'
STREAM4=0x40026070
STREAM5=0x40026088


def scenarios():
    disabled=[('read',STREAM4,4,0x200),('read',STREAM5,4,0x400)]
    clearing=[('read',STREAM4,4,0x201),('write',alias(STREAM4,0),4,0)]
    active=[('read',STREAM4,4,0x201)]
    return {
        'disabled':(disabled,False),
        'draining':(clearing+active*2+disabled,False),
        'last-allowed-poll':(clearing+active*255+disabled,False),
        'timeout':(clearing+active*256,True),
    }


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=WORK)
    parser.add_argument('--report',type=Path,default=ROOT/'reports/f401-direct-dma1-stop-tests.json')
    args=parser.parse_args()
    work=args.output.resolve()
    source=write(work/'inputs'/(NAME+'.mpas'),f'''program {NAME};
var Results: array[0..1] of DWord;
begin
  EN_DMA1_S4CR_bit:=0;
  DMA1_S5CR.EN:=0;
  Results[0]:=72;
  Results[1]:=$600D0099;
  while true do;
end.
''')
    report={'status':'passed','hardwareAccessed':False,'target':TARGET.name,'sourceSha256':sha(source),
            'scenarios':{name:{'events':len(events),'halted':halt} for name,(events,halt) in scenarios().items()},
            'profiles':[]}
    for profile in ('debug','release'):
        out=work/profile
        result=apc.build(source,[],out,profile,target=TARGET.name,libraries=[LIBRARY])
        path=out/(NAME+'.disasm.txt')
        asm=path.read_text(encoding='ascii')
        root=asm.split('<PASCALMAIN>:',1)[1].split('\n\n',1)[0] if '<PASCALMAIN>:' in asm else asm
        assert len(re.findall(r'\bblx?\s+\w+\s+<[^>]+APCSTOPDMA1STREAMAT[^>]*>',root,re.I))==2
        assert not re.search(r'\bblx?\s+\w+\s+<[^>]+CONTROLADDRESS',asm,re.I)
        assert not re.search(r'\bblx?\s+\w+\s+<[^>]+APCSTOPDMA1STREAM\$LONGWORD>',root,re.I)
        routine=asm.split('<MIKRODMA1CONFIGF401_$$_APCSTOPDMA1STREAMAT$LONGWORD>:',1)[1].split('\n\n',1)[0]
        calls=re.findall(r'\bblx?\s+\w+\s+<([^>]+)>',routine,re.I)
        assert calls==['SYSTEM_$$_HALT$LONGINT'],calls
        for name,(events,halt) in scenarios().items():
            outcome=observe(out,TARGET,events,halt=halt,image_name=NAME)
            assert outcome is None if halt else outcome[0]==[72],name
        image=out/(NAME+'.bin')
        assert result['sha256']==sha(image)
        report['profiles'].append({'profile':profile,'binSha256':result['sha256'],
                                   'disasmSha256':sha(path),'flashBytes':result['flashBytes']})
        print(profile,len(scenarios()),'exact DMA1 stop traces',flush=True)
    bad=write(work/'inputs/Negative.mpas','program Negative; begin APCStopDMA1StreamAt($40026070); end.')
    try:
        apc.build(bad,[],work/'negative','release',target=TARGET.name,libraries=[LIBRARY])
    except CompatibilityError as error:
        assert error.code=='MP036',error
        report['directHelperRejected']=True
    else:
        raise AssertionError('The generated DMA1 helper must not be callable from legacy source')
    args.report.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
