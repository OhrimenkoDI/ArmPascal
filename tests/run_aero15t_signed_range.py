"""Check paired signed comparisons and the addresses of all eight elements."""

import itertools
import json

import apc
from run_aero15t_dtcm_profile import PROFILE, TARGET, fixtures, write_fixture
from run_aero15t_real_range import observe


WORK = apc.ROOT / 'build/aero15t-signed-range'
NAME = 'AeroSignedRangeProbe'
RANGES = ((0x2000F3F8,'SSI_RAW_t',-1000,20000), (0x2000F3FC,'SSI_RAW_p',1000,31000))


def cases():
    for index in range(1,5):
        for lane,(base,field,low,high) in enumerate(RANGES):
            yield index,base+12*(index-1),13+2*index+lane,field,low,high


def program():
    bodies = []
    calls = []
    for index,_,bit,field,low,high in cases():
        name = f'CheckSigned{bit}'
        calls.append(name+';')
        source = f'MainVar.ArBlockDATA[{index}].{field}'
        destination = f'MainVar.SRL4Pack.SafStatus1.{bit}'
        bodies.extend((f'procedure {name};', 'begin',
                       f'  {destination} := ({source} < {low}) or ({source} > {high});', 'end;'))
    return '\n'.join([f'program {NAME};','uses uMainVar,uPerf;',*bodies,
                      'begin',*calls,'  while true do;','end.',''])


def signed(bits):
    return bits if bits < 0x80000000 else bits - 0x100000000


def main():
    _,units,_,_,_ = fixtures()
    source = WORK / 'inputs' / (NAME+'.mpas')
    write_fixture(source,program())
    report = {}
    for profile,fpu in (('debug','auto'),('release','auto'),('release','soft')):
        output = WORK / f'{profile}-{fpu}'
        result = apc.build(source,units,output,profile,target=TARGET.name,dtcm_layout=PROFILE,fpu=fpu)
        binary = (output/(NAME+'.bin')).read_bytes()
        symbols = {parts[2]: int(parts[0],16) for line in (output/(NAME+'.symbols.txt')).read_text().splitlines()
                   if len(parts := line.split()) == 3}
        count = 0
        for _,address,bit,_,low,high in cases():
            entry = symbols[f'P${NAME.upper()}_$$_CHECKSIGNED{bit}']
            mask = 1 << bit
            inputs = (-0x80000000,-1,0,1,low-1,low,low+1,high-1,high,high+1,0x7fffffff)
            def decide(first,second):
                return signed(first)<low or signed(second)>high, False

            for first,second,old in itertools.product(inputs,inputs,(0,mask)):
                before = (0xA557D474 & ~mask) | old
                observe(binary,entry,address,mask,first & 0xFFFFFFFF,second & 0xFFFFFFFF,before,decide)
                count += 1
        report[f'{profile}-{fpu}'] = {'flashBytes':result['flashBytes'],'cases':count,
                                      'sha256':result['sha256']}
    (WORK/'results.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(report)


if __name__ == '__main__':
    main()
