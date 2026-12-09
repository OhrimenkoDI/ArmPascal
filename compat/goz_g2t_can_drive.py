"""Import archived GOZ-G2T byte stores into verified 16-bit record fields."""

from .eth_mmio_f767 import pin_sources

FIX='goz-g2t-indexed-word-bytes'
SOURCE='ucandrive'
PULT='uethernetpultru'
MANUAL='umanuale'
SOURCES={
    SOURCE:'576d86129d062961acaf187de18b38c59cfad40dae91a1d7b405de3234eaacf0',
    PULT:'2f583051be58d5ab1c8e1ee659a244e587454a23133687dd06d26c3c421ce2d2',
    MANUAL:'b645708d00f6f10ac0b951bbee6f7edc3f7500d725628434db7ddc364a292b17',
}
FIELDS=('statusword2','actualspeed','activecurrent')


def fail(message):
    raise ValueError(f'FIX001: {FIX} {message}')


def plan(inputs,texts):
    selected=pin_sources(inputs,texts,SOURCES,fail)
    return {'id':FIX,'stage':'frontend','source':selected[SOURCE],'modules':selected,'version':1,'sha256':SOURCES[SOURCE],
            'behavior':'Retain byte stores to verified CAN and telemetry words'}


def edits_for(tokens):
    keys=[token.text.lower() for token in tokens]

    def position(pattern):
        found=[i for i in range(len(keys)) if keys[i:i+len(pattern)]==pattern]
        if len(found)!=1:
            fail('requires a single matching CANDrive token sequence')
        return found[0]

    position('aruzparam : array [ 1 .. 4 ] of tallword ;'.split())
    types=position('tallword = record controlword2 : word ; statusword2 : word ; actualspeed : integer ; activecurrent : integer ;'.split())
    run=position('procedure candriveread ; begin'.split())
    if types>=run:
        fail('requires the module-level 16-bit field declarations before CANDriveRead')

    read_index='index := ( msg_id - 4 ) div 8 ;'.split()
    status_ids='cuz1swid , cuz2swid , cuz3swid , cuz4swid : begin'.split()
    index=position(status_ids+read_index)+len(status_ids)
    if index<=run:
        fail('requires the four verified status-frame identifiers in CANDriveRead')
    # mPARM emits SUBS then LSRS in the guarded status-frame branch.
    edits=[(tokens[index+2].start,tokens[index+len(read_index)-2].end,
            'System.Word((System.LongWord(msg_id) - System.LongWord(4)) shr 3)')]
    for field_index,field in enumerate(FIELDS):
        for index,selector in enumerate(('hi','lo')):
            data=field_index*2+index
            pattern=f'{selector} ( aruzparam [ index ] . {field} ) := rxtx_data [ {data} ] ;'.split()
            start=position(pattern)
            if start<=run:
                fail('requires each byte store in CANDriveRead')
            expression=''.join(token.text for token in tokens[start+2:start+8])
            slot=int(selector=='hi')
            edits.append((tokens[start].start,tokens[start+8].end,f'System.PByte(@{expression})[{slot}]'))
    cycle=position('ccancyclecount : word = ccancycle / csypercycle ;'.split())
    edits.append((tokens[cycle+1].start,tokens[cycle+2].end,''))
    for slash in [cycle+5, *(position(f'ccancyclecount * {slot} / 5 : begin'.split())+3
                             for slot in range(5))]:
        edits.append((tokens[slash].start,tokens[slash].end,' div '))
    zero=position('aruzparam [ i ] . setpointspeed := 0.0 ;'.split())+7
    edits.append((tokens[zero].start,tokens[zero].end,'0'))
    return edits


def pult_edits(tokens):
    keys=[token.text.lower() for token in tokens]
    desired={
        tuple('regforpult . ard003xx [ 0 ]'.split()):2,
        tuple('regfrompult . ard003xx [ 25 + i ]'.split()):2,
    }
    declarations=[
        'regforpult : tregforpult ;', 'regfrompult : tregfrompult ;',
        'ard003xx : array [ 0 .. 19 ] of word ;',
        'ard003xx : array [ 25 .. 50 ] of integer ;',
    ]
    for declaration in declarations:
        pattern=declaration.split()
        if sum(keys[i:i+len(pattern)]==pattern for i in range(len(keys)))!=1:
            fail('requires archived telemetry record and array definitions')
    edits=[]
    for operand,expected_count in desired.items():
        for selector in ('lo','hi'):
            pattern=[selector,'(',*operand,')',':=']
            starts=[i for i in range(len(keys)) if keys[i:i+len(pattern)]==pattern]
            if len(starts)!=expected_count:
                fail('requires the eight verified telemetry byte stores')
            for start in starts:
                end=start+len(pattern)-2
                expression=''.join(token.text for token in tokens[start+2:end])
                slot=int(selector=='hi')
                edits.append((tokens[start].start,tokens[end].end,f'System.PByte(@{expression})[{slot}]'))
    for index,name in ((2,'VAL_U'),(4,'VAL_I0')):
        pattern=f'regforpult . ard003xx [ {index} ] := mainvar . akbstate . {name.lower()} ;'.split()
        starts=[i for i in range(len(keys)) if keys[i:i+len(pattern)]==pattern]
        if len(starts)!=1:
            fail('requires both measured float-to-Word battery telemetry stores')
        start,=starts
        code=f'System.Word(APCGozWindowReal.LegacyF32ToUInt32(MainVar.AKBState.{name}))'
        edits.append((tokens[start+7].start,tokens[start+len(pattern)-2].end,code))
    return edits


def verified_manual_constant(owner, name):
    from .capacities import CapacityConstants

    definitions={
        'c100msec':('100 div 20',5),
        'c1sec':('1000 div 20',50),
        'c2sec':('c1sec * 2',100),
    }
    if owner.name=='uperf' and name=='cregmanual':
        matches=[i for i in owner.declarations if owner.keys[i]==name]
        if len(matches)==1 and owner.public(matches[0]):
            index,=matches
            if owner.keys[index:index+4]==[name,'=','2',';']:
                return 2
        return None
    if owner.name!='umainconst' or name not in ('c100msec','c2sec'):
        return None
    constants=CapacityConstants(owner.tokens)
    required=(name,'c1sec') if name=='c2sec' else (name,)
    for key in required:
        expression,_=definitions[key]
        entries=constants.definitions.get(key,())
        if len(entries)!=1 or key in constants.shadowed:
            return None
        index,span=entries[0]
        if not owner.public(index) or span is None or owner.keys[span[0]:span[1]]!=expression.split():
            return None
    return definitions[name][1]


def manual_edits(tokens):
    keys=[token.text.lower() for token in tokens]
    rhs={
        7:('onlinelidfront','onlinelidback','onlineliddata','onlineuz1','onlineuz2','onlineuz3','onlineuz4','onlinemont'),
        8:('onlineakb','ixbt1','ixbt2','ssafetycircuit and not ixbt1 and not ixbt2 and not ssafetyplc and ixradioon',
           '( regfrompult . ard003xx [ 34 ] = cval_reset )','0','0','0'),
        12:('not ixkf1ready','0','0','0','0','0','0','0'),
    }
    header='var kspeed : real ; procedure radiomanualecycle ; begin'.split()
    declarations=[i for i in range(len(keys)) if keys[i:i+len(header)]==header]
    if len(declarations)!=1 or {'apctelemetryword','apctelemetrybit'}.intersection(keys):
        fail('requires a separate unshadowed name for the two telemetry temporaries')
    start,=declarations
    end=tokens[start+4].end
    edits=[(end,end,' APCTelemetryWord, APCTelemetryBit: Word;')]
    # The archived eager OR loads RegRab before the hardware bit.
    pattern='ixradioon or ( regrab = cregmanual )'.split()
    starts=[i for i in range(len(keys)) if keys[i:i+len(pattern)]==pattern]
    if len(starts)!=1:
        fail('requires the single archived RegRab/ixRadioOn test')
    i,=starts
    edits.append((tokens[i].start,tokens[i+len(pattern)-1].end,'(RegRab = cRegManual) or ixRadioOn'))
    for index, values in rhs.items():
        name=f'RegForPult.arD003xx[{index}]'
        for bit,value in enumerate(values):
            pattern=f'regforpult . ard003xx [ {index} ] . {bit} := {value} ;'.split()
            starts=[i for i in range(len(keys)) if keys[i:i+len(pattern)]==pattern]
            if len(starts)!=1:
                fail('requires all 24 archived telemetry bit writes')
            i,=starts
            val=' '.join(token.text for token in tokens[i+9:i+len(pattern)-1])
            if index==8 and bit==3:
                # mPARM reads ixBt1 before sSafetyCircuit in this eager AND.
                val='not ixBt1 and sSafetyCircuit and not ixBt2 and not sSafetyPLC and ixRadioOn'
            if index==8 and bit==4:
                val=f'Ord({val})'
            mask=0xffff^(1<<bit)
            # Keep the archived RHS-before-destination ordering. Update only
            # the selected Word to avoid rewriting its adjacent array slot.
            code=(f'APCTelemetryBit := {val}; APCTelemetryWord := {name}; '
                  f'{name} := (APCTelemetryWord and ${mask:04X}) or ((APCTelemetryBit and 1) shl {bit})')
            edits.append((tokens[i].start,tokens[i+len(pattern)-2].end,code))
    return edits


def apply_project(prepared,inputs,applied,target,layout):
    selected=next((fix for fix in applied if fix['id']==FIX),None)
    if selected is None:
        return prepared
    if target!='STM32F767ZI' or layout!='goz-g2t':
        fail('requires the measured STM32F767ZI GOZ-G2T profile')
    from .frontend import tokenize
    from .preprocessor import replace_mapped_text

    updated=prepared.copy()
    for module, transform in ((SOURCE,edits_for),(PULT,pult_edits),(MANUAL,manual_edits)):
        path=selected['modules'][module]
        index,=(i for i,item in enumerate(inputs) if str(item)==path)
        source,mapping=prepared[index]
        tokens=[token for token in tokenize(source,path) if token.kind not in ('comment','space')]
        updated[index]=replace_mapped_text(mapping,transform(tokens))
    return updated
