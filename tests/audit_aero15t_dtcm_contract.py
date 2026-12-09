"""Check the Aero15t DTCM ownership contract against the archived listing."""

import json
import re

from audit_aero15t_dtcm_startup import DTCM, DTCM_SIZE, LISTING, LISTING_SHA, OVERLAY_END, OVERLAY_START, ROOT
from audit_aero15t_dtcm_types import DTCM_WRITES, EXPECTED, WORK as TYPES, project_modules, type_graph
from audit_aero15t_frontend import INCLUDES, PROJECT, SNAPSHOT, UNITS
from compat.absolute_ram import bind_absolute_ram
from compat.callback_project import Module
from compat.corpus import sha, verify_snapshot
from compat.device_flags import KNOWN_PREDEFINED, predefined_flags
from compat.frontend import tokenize
from compat.includes import IncludeResolver
from compat.preprocessor import flags_from_pld, preprocess
from compat.project import build_inputs, read_source
from compat.records import field_spans, record_definitions


WORK = ROOT/'build/aero15t-dtcm-contract'
WORD_NAMES = 'mainstatus inpphys inpprog inpmask inpuser outphys outprog outmask outuser'.split()
BYTE_NAMES = 'sregstatus smanstatus sonlinefailure0 ssafetyfailure'.split()
RECORD, RECORD_BYTES, NESTED_FIELD = 0x2000F000, 1288, 0x2000F300
CRC_DR = 0x40023000


def active_modules():
    listed, flags_files, includes, project = build_inputs(PROJECT,(),(INCLUDES,))
    assert len(listed)==31 and project['device']=='STM32F767ZI'
    paths = [*listed,*UNITS]
    flags = predefined_flags(project['device'])
    for path in flags_files:
        flags.update(flags_from_pld(read_source(path)[0],str(path)))
    resolver = IncludeResolver({path.parent for path in paths},includes)
    modules = {}
    for path in paths:
        source, _ = preprocess(read_source(path)[0],str(path),flags,include_loader=resolver,
                               known_flags=KNOWN_PREDEFINED)
        module = Module([t for t in tokenize(source,str(path)) if t.kind not in ('comment','space')],str(path))
        assert module.name not in modules
        modules[module.name] = module
    return modules, project['device']


def find_absolute(modules):
    fixed = {}
    unresolved = []
    for owner,module in modules.items():
        keys = module.keys
        for index,key in enumerate(keys):
            if key!='absolute':
                continue
            stop = keys.index(';',index+1)
            expression = ' '.join(keys[index+1:stop])
            value = re.fullmatch(r'(0x[0-9a-f]+|\$[0-9a-f]+|[0-9]+)(?: ([+-]) ([0-9]+))?',expression)
            if value is None:
                unresolved.append((owner,module.tokens[index].line,expression))
                continue
            base,operator,offset = value.groups()
            address = int(base.lstrip('$'),16 if base.startswith(('0x','$')) else 10)
            if operator:
                address += int(offset) if operator=='+' else -int(offset)
            if not DTCM<=address<DTCM+DTCM_SIZE:
                continue
            colon = max(j for j in range(index) if keys[j]==':')
            name = keys[colon-1]
            assert module.public(colon-1) and keys[index-1]==';'
            assert (owner,name) not in fixed
            fixed[(owner,name)] = (address, ' '.join(keys[colon+1:index-1]))
    return fixed, unresolved


def symbolic_peripherals(modules, unresolved):
    hal = modules['hal_stm32f7xx']
    assert any(dep=='hal_stm32f7xx' for dep,_ in modules['hal_ethernet'].imports)
    terms = {'periph_base':(None,0x40000000),'apb2periph_base':('periph_base',0x10000),
             'ahb1periph_base':('periph_base',0x20000),'syscfg':('apb2periph_base',0x3800),
             'eth':('ahb1periph_base',0x8000)}
    terms.update({'gpio'+name:('ahb1periph_base',index*0x400) for index,name in enumerate('abcdefg')})
    addresses = {}
    for name,(base,offset) in terms.items():
        start, = (i for i in range(len(hal.keys)-4) if hal.public(i)
                  and hal.keys[i:i+4]==[name,':','dword','='])
        stop = hal.keys.index(';',start+4)
        terms_keys = hal.keys[start+4:stop]
        if base is not None:
            assert terms_keys[:2]==[base,'+']
        literal, = terms_keys[2:] if base is not None else terms_keys
        assert int(literal,16)==offset
        addresses[name] = offset+(addresses[base] if base is not None else 0)
    assert len(unresolved)==11 and all(owner in ('hal_stm32f7xx','hal_ethernet') for owner,_,_ in unresolved)
    return [{'owner':owner,'line':line,'constant':name,'address':hex(addresses[name])}
            for owner,line,name in unresolved]


def owner_contract(modules,target):
    expected = {('uperf',name):(RECORD+i*4,'dword') for i,name in enumerate(WORD_NAMES)}
    expected.update({('uperf',name):(RECORD+i,'byte') for i,name in enumerate(BYTE_NAMES)})
    expected.update({('umainvar','headmainvar'):(OVERLAY_START,'array [ 0 .. 1500 - 1 ] of byte'),
                     ('umainvar','headmainvar32'):(OVERLAY_START,'array [ 0 .. 375 - 1 ] of dword'),
                     ('umainvar','mainvar'):(RECORD,'tmainvar')})
    fixed,unresolved = find_absolute(modules)
    assert fixed==expected,(set(fixed.keys())-set(expected.keys()),set(expected.keys())-set(fixed.keys()),fixed)
    owner = modules['umainvar']
    fields = next(row for row in record_definitions(owner.tokens,{}) if row['name']=='tmainvar')
    first = list(field_spans(owner.tokens,fields['start'],fields['end']))[:9]
    assert [owner.keys[names[0]] for names,_,_ in first]==WORD_NAMES
    assert all(len(names)==1 and owner.keys[start:stop]==['dword'] for names,start,stop in first)
    aliases = modules['uperf']
    bindings,_,covered,fixed_record = bind_absolute_ram(aliases.tokens,aliases.path,target)
    assert bindings=={name.upper():(address,32 if kind=='dword' else 8)
                      for (unit,name),(address,kind) in expected.items() if unit=='uperf'}
    assert len(covered)==13 and not fixed_record
    return [{'owner':unit,'name':name,'address':hex(address),'type':kind}
            for (unit,name),(address,kind) in sorted(fixed.items(),key=lambda item:item[1][0])],symbolic_peripherals(modules,unresolved)


def archive_contract():
    source = LISTING.read_text(encoding='cp1251')
    assert sha(LISTING)==LISTING_SHA
    symbols = {name:(int(address,16),int(size)) for address,size,name in
               re.findall(r'^0x([0-9A-Fa-f]+)\s+\[(\d+)\]\s+([A-Za-z0-9_]+)\s*$',source,re.M)}
    expected = {'_HeadMainVar':(OVERLAY_START,1500),'_HeadMainVar32':(OVERLAY_START,1500),'_MainVar':(RECORD,RECORD_BYTES)}
    word_offsets = {name:i*4 for i,name in enumerate(WORD_NAMES)}
    for name,value in symbols.items():
        if name[1:].casefold() in word_offsets:
            assert value==(RECORD+word_offsets[name[1:].casefold()],4)
            expected[name]=value
    assert len(expected)==12 and all(symbols[name]==value for name,value in expected.items())
    ordinary_end = max(address+size for name,(address,size) in symbols.items()
                       if DTCM<=address<DTCM+DTCM_SIZE and size and name not in expected)
    assert ordinary_end==0x2000C834
    rows = {int(address,16):(opcode,operand) for address,opcode,operand in
            re.findall(r'^0x([0-9A-Fa-f]+)\s+0x([0-9A-Fa-f]+)[ \t]+(\S[^\r\n]*)',source,re.M)}

    def literal(load):
        instruction = int(rows[load][0],16)
        assert instruction & 0xF800==0x4800
        cell = ((load+4)&~3)+(instruction&255)*4
        raw = rows[cell][0]
        assert len(raw)==8
        return int(raw[:4],16)|(int(raw[4:],16)<<16)

    for index,site in enumerate((0x08001ED0,0x08001ED6,0x08001EDC,0x08001EE2)):
        assert literal(site)==OVERLAY_START+index and rows[site+2][1].startswith('STRB')
    assert literal(0x0800C83C)==symbols['_TimerOven'][0] and symbols['_TimerOven'][1]==2
    assert literal(0x0800C84C)==NESTED_FIELD
    for address,instruction in ((0x0800C83E,'LDRH'),(0x0800C84E,'LDR'),(0x0800C850,'BFI'),
                                (0x0800C854,'STR'),(0x08001770,'STRB'),(0x080017A8,'LDRB'),
                                (0x080017AA,'STRB'),(0x080017F6,'LSLS'),(0x080017FC,'LDR'),
                                (0x080017FE,'STR'),(0x08001832,'LDRB'),(0x08001834,'STRB'),
                                (0x080018E6,'STRB'),(0x080018F6,'BL')):
        assert rows[address][1].split()[0]==instruction
    for site in (0x0800176A,0x080017A4,0x080017F8,0x0800182E,0x080018E0,0x080018F4):
        assert literal(site)==OVERLAY_START
    assert literal(0x08001798)==literal(0x080017D2)==CRC_DR
    assert rows[0x08001766][1].endswith('#1292')
    assert rows[0x080017DE][1].startswith('SUBS') and rows[0x080017DE][1].endswith('#1')
    assert rows[0x080017E2][1].startswith('LSRS') and rows[0x080017E2][1].endswith('#2')
    assert rows[0x080017E6][1].startswith('SUBS') and rows[0x080017E6][1].endswith('#1')
    assert rows[0x080017F0][1].startswith('BHI') and rows[0x080017F6][1].endswith('#2')
    framed_bytes = 4+RECORD_BYTES+1+8+1
    assert OVERLAY_START+framed_bytes<=OVERLAY_END
    return {'ordinaryStorageEnd':hex(ordinary_end),'crcDataRegister':hex(CRC_DR),
            'timerOvenArchiveAddress':hex(symbols['_TimerOven'][0]),'safStatusAddress':hex(NESTED_FIELD),
            'archiveStateFrame':{'headStart':hex(OVERLAY_START),'recordStart':hex(RECORD),
                                 'recordWordReads':RECORD_BYTES//4,'tailStart':hex(RECORD+RECORD_BYTES),
                                 'stopExclusive':hex(OVERLAY_START+framed_bytes),'bytes':framed_bytes}}


def archived_probes():
    declarations,names = type_graph(project_modules())
    types = json.loads((TYPES/'results.json').read_bytes())
    assert len(names)==16 and types['declarations']==names
    fixture = TYPES/'inputs/AeroTypeProbe.mpas'
    assert types['sourceSha256']==sha(fixture)
    assert '\ntype\n'+declarations+'\n  RawPointer' in fixture.read_text(encoding='ascii')
    assert types['mPARM']['values']==EXPECTED
    for profile in ('debug','release'):
        entry = types['profiles'][profile]
        assert entry['values']==EXPECTED and entry['dtcmWrites']==[list(row) for row in DTCM_WRITES]
        assert entry['binSha256']==sha(TYPES/profile/'AeroTypeProbe.bin')
    startup = json.loads((ROOT/'build/aero15t-dtcm-startup-audit/results.json').read_bytes())
    assert startup['listingSha256']==LISTING_SHA and startup['wordStores']==15734
    assert int(startup['firstStore'],16)==DTCM and int(startup['firstUntouched'],16)==OVERLAY_END
    return {'declaredTypes':len(names),'measuredTypeValues':EXPECTED[:5],
            'archiveStartupStores':startup['wordStores'],'overlayBytes':startup['overlayBytesZeroed']}


def main():
    before = verify_snapshot(SNAPSHOT), verify_snapshot(INCLUDES)
    modules,target = active_modules()
    fixed, peripherals = owner_contract(modules,target)
    archive = archive_contract()
    preserved = archived_probes()
    assert before==(verify_snapshot(SNAPSHOT),verify_snapshot(INCLUDES))
    result = {'target':target,'activeModules':len(modules),'fixedDeclarations':fixed,
              'symbolicPeripheralDeclarations':peripherals,'archive':archive,'savedProofs':preserved,
              'proposedStorage':{'start':hex(OVERLAY_START),'stopExclusive':hex(OVERLAY_END),
                                 'clearWordStores':(OVERLAY_END-OVERLAY_START)//4}}
    WORK.mkdir(parents=True,exist_ok=True)
    (WORK/'contract.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(len(modules),'modules,',len(fixed),'fixed declarations,',len(peripherals),'verified symbolic peripheral declarations')
    print(json.dumps({key:result[key] for key in ('archive','savedProofs','proposedStorage')},indent=2))


if __name__=='__main__':
    main()
