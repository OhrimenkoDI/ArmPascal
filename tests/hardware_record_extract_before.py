"""Physical investigation of a reviewed computation-only failing image."""
import argparse,json
from datetime import datetime,timezone
import f401_flash_runner as flash

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--execute',action='store_true');args=parser.parse_args()
    if not args.execute:parser.error('Explicit --execute is required for this historical hardware reproduction')
    ROOT=flash.ROOT;WORK=ROOT/'build/record-extract-investigation'
    report=json.loads((WORK/'report.json').read_bytes())
    result={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareTested':False,
            'scope':'Diagnostic reproduction of pure record extraction. No GPIO/USB/DMA. Known incorrect output is recorded, not accepted as correctness.',
            'softwareReportSha256':flash.sha(WORK/'report.json'),'cases':[]}
    try:
        for mode in ('debug','release','nopeephole'):
            row=next(r for r in report['images'] if r['target']=='STM32F401CC' and r['mode']==mode)
            out=WORK/'STM32F401CC'/mode;name='RecordExtractProbe';image=out/(name+'.bin')
            assert flash.sha(image)==row['imageSha256']
            symbols={p[2]:int(p[0],16) for line in (out/(name+'.symbols.txt')).read_text().splitlines() if len(p:=line.split())==3}
            addresses=[v for k,v in symbols.items() if k.endswith('_$$_RESULTS')];assert len(addresses)==1
            actual,metadata=flash.run(image,symbols,addresses[0],28,out/'hardware-before')
            assert actual[-1]==0x600D0092
            record={'mode':mode,'hardware':metadata,'actual':actual[:-1],'matchesOracle':actual[:-1]==report['expected'],
                    'matchesEmulation':actual[:-1]==row['actual'],'mismatches':[(i,a,b) for i,(a,b) in enumerate(zip(actual,report['expected'])) if a!=b]}
            result['cases'].append(record);result['hardwareTested']=True
            assert record['matchesEmulation'],record
            print(mode,'oracle',record['matchesOracle'],'emulation',record['matchesEmulation'],flush=True)
        assert [r['matchesOracle'] for r in result['cases']]==[True,False,True]
        result['status']='incorrect Release result reproduced on physical F401; Debug and nopeephole controls pass'
    finally:(WORK/'hardware-before.json').write_text(json.dumps(result,indent=2)+'\n')

if __name__=='__main__':main()
