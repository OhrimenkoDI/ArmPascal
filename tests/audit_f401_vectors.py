"""Read-only F401 vector-number audit against pinned official ST sources.

No handler binding, NVIC setup or hardware execution is implemented here.
Public ST downloads belong in build/f401-irq-audit, never original projects.
"""
import datetime,hashlib,json,re,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from compat.targets import TARGETS
WORK=ROOT/'build/f401-irq-audit'
ALIASES={'svcall':'svc','exti16_pvd':'pvd','exti21_tamp_stamp':'tamp_stamp',
    'exti22_rtc_wkup':'rtc_wkup','exti17_rtc_alarm':'rtc_alarm','exti18_otg_fs_wkup':'otg_fs_wkup'}
CORE={'nonmaskableint':'nmi','memorymanagement':'memmanage','svcall':'svc','debugmonitor':'debugmon'}
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def st_vectors(text):
    region=text.split('g_pfnVectors:',1)[1].split('.size',1)[0]
    result=re.findall(r'^\s*\.word\s+(\w+)',region,re.M)
    assert len(result)==101 and result[:2]==['_estack','Reset_Handler'],result[:3]
    return result

def compare(definitions,slots,header):
    values=re.findall(r'\bconst\s+IVT_INT_(\w+)\s*=\s*(\d+)\s*;',definitions,re.I)
    assert len(values)==99 and len({n.lower() for n,v in values})==99,'Incomplete or duplicated legacy IVT declarations'
    assert {int(v) for n,v in values}==set(range(2,101)),'Duplicate or missing legacy vector index'
    enum=header.split('typedef enum',1)[1].split('} IRQn_Type',1)[0]
    irqs=re.findall(r'\b(\w+)_IRQn\s*=\s*(-?\d+)\b',enum)
    assert irqs and max(int(v) for n,v in irqs)==84
    for name,value in irqs:
        value=int(value);actual=slots[value+16].lower()
        canonical=CORE.get(name.lower(),name.lower())
        expected=canonical+('_handler' if value<0 else '_irqhandler')
        assert actual==expected,('CMSIS/startup mismatch',name,value,actual,expected)
    rows=[]
    for name,value in values:
        index=int(value);actual=slots[index].lower();reserved=name.lower().startswith('reserved')
        if reserved:expected='0'
        else:expected=ALIASES.get(name.lower(),name.lower())+('_handler' if index<16 else '_irqhandler')
        assert actual==expected,('Legacy/ST mismatch',name,index,actual,expected)
        rows.append({'legacyName':'IVT_INT_'+name,'vectorIndex':index,'tableByteOffset':index*4,
            'externalIrqNumber':index-16 if index>=16 and not reserved else None,
            'stHandler':slots[index],'reserved':reserved})
    return rows,len(irqs)

def main():
    pinned=json.loads((ROOT/'tests/reference/f401-vector-sources.json').read_text(encoding='utf-8'))
    revision=pinned['revision']
    for name,item in pinned['sources'].items():assert sha(WORK/name)==item['sha256'], 'Pinned ST source mismatch: '+name
    assert re.fullmatch('[0-9a-f]{40}',revision)
    report={'status':'running','createdUtc':datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'hardwareTested':False,'stRevision':revision,'targets':{},'sources':{},
        'scope':'Read-only IVT indices and CMSIS IRQ/startup cross-check. Does not implement iv/ics, NVIC calls, ISR ABI, vector binding or hardware interrupts.'}
    try:
        for target in ('STM32F401CC','STM32F401RC','STM32F401RE'):
            kind='xe' if target.endswith('RE') else 'xc'
            startup=WORK/('startup_stm32f401'+kind+'.s');header=WORK/('stm32f401'+kind+'.h')
            for path,remote in [(startup,'Source/Templates/gcc/'+startup.name),(header,'Include/'+header.name)]:
                report['sources'][path.name]={'sha256':sha(path),'url':'https://raw.githubusercontent.com/STMicroelectronics/cmsis-device-f4/'+revision+'/'+remote}
            definitions=ROOT/'build/gpio-layer-tests/native-definitions/compiler/Defs'/(target+'.mpas')
            text=definitions.read_text(encoding='cp1251');h=header.read_text(encoding='utf-8');slots=st_vectors(startup.read_text(encoding='utf-8'))
            rows,enum_count=compare(text,slots,h)
            assert TARGETS[target].irqs+16==len(slots)
            # Deliberate corruption must be detected, not normalized into agreement.
            corrupted=re.sub(r'(const\s+IVT_INT_TIM2\s*=\s*)44;',r'\g<1>45;',text,flags=re.I)
            assert corrupted!=text
            try:compare(corrupted,slots,h)
            except AssertionError:pass
            else:raise AssertionError('Changed TIM2 constant was not detected')
            bad_slots=slots.copy();bad_slots[44]='TIM3_IRQHandler'
            try:compare(text,bad_slots,h)
            except AssertionError:pass
            else:raise AssertionError('CMSIS/startup mismatch was not detected')
            report['targets'][target]={'definitionsCopy':str(definitions.relative_to(ROOT)),
                'definitionsSha256':sha(definitions),'verifiedLegacyConstants':len(rows),
                'verifiedCmsisDeclarations':enum_count,'vectorWords':len(slots),
                'reservedSlots':sum(r['reserved'] for r in rows),'mutationChecksPassed':2,'vectors':rows}
            print(target,len(rows),'legacy IVT constants verified against ST,',enum_count,'CMSIS IRQ declarations',flush=True)
        report['status']='passed'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:
        report['sourceHashes']={p:sha(ROOT/p) for p in ['tests/audit_f401_vectors.py','tests/reference/f401-vector-sources.json','compat/targets.py']}
        (ROOT/'reports/f401-vector-audit.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')

if __name__=='__main__':main()
