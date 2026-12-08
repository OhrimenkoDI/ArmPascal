"""Read-only register/bit inventory, independently checked against pinned ST CMSIS."""
from pathlib import Path
from datetime import datetime,timezone
import ast,hashlib,json,re
from compat.frontend import tokenize
from compat.project import read_source
from compat.corpus import verify_snapshot
ROOT=Path(__file__).resolve().parents[1]
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()

def cmsis(text):
    macros=dict(re.findall(r'^#define\s+(\w+)\s+([^\n]+)',text,re.M))
    def value(name):
        expr=macros[name].split('/*')[0].strip()
        expr=re.sub(r'\b(0x[0-9a-fA-F]+|[0-9]+)[uUlL]+\b',r'\1',expr)
        def walk(node):
            if isinstance(node,ast.Constant) and type(node.value)==int:return node.value
            if isinstance(node,ast.Name):return value(node.id)
            if isinstance(node,ast.BinOp):
                a,b=walk(node.left),walk(node.right)
                if isinstance(node.op,ast.Add):return a+b
                if isinstance(node.op,ast.LShift):return a<<b
                if isinstance(node.op,ast.BitOr):return a|b
            raise ValueError(('Unsupported macro syntax',name,ast.dump(node)))
        return walk(ast.parse(expr,mode='eval').body)
    structs={}
    for body,name in re.findall(r'typedef\s+struct\s*\{([^{}]*)\}\s*(\w+);',text,re.S):
        offset=0;fields={};body=re.sub(r'/\*.*?\*/','',body,flags=re.S)
        for declaration in body.split(';'):
            if not declaration.strip():continue
            m=re.fullmatch(r'\s*(?:__IO\s+|__I\s+|__O\s+)?uint32_t\s+(\w+)(?:\[(\d+)\])?\s*',declaration)
            if not m:fields={};break
            fields[m[1]]=offset;offset+=4*int(m[2] or 1)
        if fields:structs[name]=fields
    def address(name):
        m=re.fullmatch(r'(DMA[12])_S([0-7])(CR|NDTR|PAR|M0AR|M1AR|FCR)',name)
        if m:return value(m[1]+'_Stream'+m[2]+'_BASE')+structs['DMA_Stream_TypeDef'][m[3]]
        family,field=name.split('_',1)
        kind={'USART1':'USART','DMA1':'DMA','DMA2':'DMA','RCC':'RCC','TIM3':'TIM'}[family]
        if kind=='TIM':field=field.removesuffix('_Output').removesuffix('_Input')
        return value(family+'_BASE')+structs[kind+'_TypeDef'][field]
    def bit(alias):
        m=re.fullmatch(r'([A-Z]+)([012]?)_DMA[12]_S[0-7](CR|FCR)_bit',alias)
        if not m:raise ValueError(('Unknown named bit',alias))
        return value('DMA_Sx'+m[3]+'_'+m[1]+'_Pos')+int(m[2] or 0)
    return address,bit,value

def main():
    snapshot=ROOT/'legacy-snapshots/autonomy-20261206/GozStend';verify_snapshot(snapshot)
    source=snapshot/'uUSART1DMA2p401.mpas';text=read_source(source)[0]
    tokens=[t for t in tokenize(text,str(source)) if t.kind not in ('comment','space')]
    names={t.text for t in tokens if t.kind=='id'}
    registers=sorted(n for n in names if re.fullmatch(r'(?:USART1_(?:SR|DR|CR[123])|DMA2_(?:HISR|HIFCR|S[57](?:CR|FCR|NDTR|PAR|M0AR))|RCC_AHB1ENR)',n))
    bits=sorted(n for n in names if re.fullmatch(r'[A-Z]+[012]?_DMA2_S[57](?:CR|FCR)_bit',n))
    pinned=json.loads((ROOT/'tests/reference/f401-vector-sources.json').read_bytes())
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'hardwareTested':False,
      'scope':'Static lexical occurrences and independent constant/address checks for one real F401 serial unit. No implementation, peripheral access, timing or full-project success claim.',
      'sourceHashes':{'tests/audit_f401_serial_requirements.py':sha(Path(__file__)),'compat/frontend.py':sha(ROOT/'compat/frontend.py'),str(source.relative_to(ROOT)):sha(source)},
      'targets':{},'registerOccurrences':[],'bitOccurrences':[],'listingCrossChecks':[]}
    local_bindings=re.findall(r'Local_(\w+)\s*:\s*sbit\s+at\s+(\w+)\.B(\d+)',text)
    for i,t in enumerate(tokens):
        if t.text not in registers and t.text not in bits:continue
        before=tokens[i-1].text.lower() if i else '';after=tokens[i+1].text if i+1<len(tokens) else ''
        kind='address-of' if before=='@' else 'sbit-binding' if before=='at' else 'direct-write' if after==':=' else 'member-access' if after=='.' else 'read-or-expression'
        report['registerOccurrences' if t.text in registers else 'bitOccurrences'].append({'name':t.text,'line':t.line,'column':t.column,'lexicalContext':kind})
    try:
        for target,header in [('STM32F401CC','stm32f401xc.h'),('STM32F401RC','stm32f401xc.h'),('STM32F401RE','stm32f401xe.h')]:
            path=ROOT/'build/f401-irq-audit'/header;assert sha(path)==pinned['sources'][header]['sha256']
            address,bit,value=cmsis(path.read_text(encoding='utf-8'))
            defs=ROOT/'build/gpio-layer-tests/native-definitions/compiler/Defs'/(target+'.mpas')
            legacy=read_source(defs)[0]
            addresses={n:int(v,16) for n,v in re.findall(r'(\w+)\s*:\s*dword;\s*absolute\s*0x([0-9a-fA-F]+)',legacy)}
            aliases={n:(reg,int(v)) for n,reg,v in re.findall(r'(\w+)\s*:\s*sbit\s+at\s+(\w+)\.B(\d+)',legacy)}
            row={'header':str(path.relative_to(ROOT)),'headerSha256':sha(path),'headerUrl':pinned['sources'][header]['url'],
                 'definitionsCopy':str(defs.relative_to(ROOT)),'definitionsSha256':sha(defs),'registers':[],'namedBits':[],'localBits':[]}
            report['targets'][target]=row
            for name in registers:
                expected=address(name);assert addresses[name]==expected,(target,name,hex(addresses[name]),hex(expected))
                row['registers'].append({'name':name,'address':expected,'hex':f'0x{expected:08X}'})
            for name in bits:
                reg,actual=aliases[name];expected=bit(name);assert actual==expected,(target,name,actual,expected)
                assert addresses[reg]==address(reg)
                row['namedBits'].append({'name':name,'register':reg,'bit':expected,'bitBandAlias':0x42000000+32*(address(reg)-0x40000000)+4*expected})
            short=int(re.search(r'const\s+DMA2EN\s*=\s*(\d+);\s*register;',legacy)[1])
            assert short==value('RCC_AHB1ENR_DMA2EN_Pos')==22
            row['shortConstant']={'name':'DMA2EN','value':short,'isBitPositionNotMask':True}
            for name,reg,number in local_bindings:
                field=name.removesuffix('_bit').removesuffix('_'+reg)
                prefix=reg.replace('USART1_','USART_').replace('DMA2_','DMA_')
                expected=value(prefix+'_'+field+'_Pos');assert int(number)==expected,(target,name,number,expected)
                row['localBits'].append({'name':'Local_'+name,'register':reg,'bit':expected,'bitBandAlias':0x42000000+32*(address(reg)-0x40000000)+4*expected})
        listing=ROOT/'legacy-snapshots/listings-20261207/GozStend/F401.lst'
        report['sourceHashes'][str(listing.relative_to(ROOT))]=sha(listing)
        known={x['name']:{x['address']:'whole-register address'} for x in report['targets']['STM32F401RC']['registers']}
        known.update({x['name']:{x['bitBandAlias']:'named bit-band alias'} for x in report['targets']['STM32F401RC']['namedBits']})
        for binding in report['targets']['STM32F401RC']['localBits']:
            known[binding['register']][binding['bitBandAlias']]='local bit-band alias '+binding['name']
        for loc,raw,name in re.findall(r'^0x([0-9A-Fa-f]+)\s+0x([0-9A-Fa-f]{8})\s+(\w+)\+0\s*$',listing.read_text(encoding='cp1251'),re.M):
            if name not in known:continue
            # MikroE LST prints this 32-bit literal as low halfword then high halfword.
            actual=int(raw[4:]+raw[:4],16);assert actual in known[name],(name,raw,hex(actual),known[name])
            report['listingCrossChecks'].append({'name':name,'listingAddress':int(loc,16),'printedHex':raw,'decodedValue':actual,'addressKind':known[name][actual]})
        assert report['listingCrossChecks'],'No independently checked listing literals'
        report['summary']={'registersPerTarget':len(registers),'namedBitsPerTarget':len(bits),'targets':3,
          'localBitsPerTarget':len(local_bindings),'registerOccurrences':len(report['registerOccurrences']),'bitOccurrences':len(report['bitOccurrences']),'listingLiteralsChecked':len(report['listingCrossChecks'])}
        report['unimplementedRequirements']=['whole register volatile read/write policies','USART SR then DR read side effects','DMA disabled-stream configuration and readback','named bit scope and constant positions vs masks','address-of SFR and RAM buffers','UART1_Init_Advanced and pin/clock descriptors','bounded memcpy and DMA buffer lifetime/length','full program imports and clock configuration']
        report['status']='passed static audit; implementation incomplete'
    except Exception as exc:report.update(status='failed',error=str(exc));raise
    finally:(ROOT/'reports/f401-serial-requirements.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())
    verify_snapshot(snapshot);print(report['summary'])
if __name__=='__main__':main()
