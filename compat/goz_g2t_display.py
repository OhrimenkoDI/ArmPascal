"""Import the verified GOZ-G2T monitor records and CP1251 display messages."""

from .eth_mmio_f767 import pin_sources
from .goz_shuttle_display import battery_storage_edits, command_byte_edits, message_table_edits

FIX='goz-g2t-monitor-display'
SOURCE='umonitor'
SHA='d248e41efba6407baa50766eb31bd655f3388ea22a2d272516845941d49aa65f'


def fail(message):
    raise ValueError(f'FIX001: {FIX} {message}')


def plan(inputs,texts):
    selected=pin_sources(inputs,texts,{SOURCE:SHA},fail)
    return {'id':FIX,'stage':'frontend','source':selected[SOURCE],'version':1,'sha256':SHA,
            'behavior':'Retain 22 CP1251 messages, display records and monitor reply byte fields'}


def response_edits(tokens):
    keys=[token.text.lower() for token in tokens]
    specs={
        'tmitdata14':('mitdata0',tuple(f'b{i}' for i in range(7,-1,-1)),tuple(f'b{i}' for i in range(7,-1,-1))),
        'tmitdata18':('mitdata1',tuple(f'b{i}' for i in range(7,-1,-1)),()),
        'tultradata23':('ultradata23',tuple(f'b{i}{j}' for i in range(4) for j in range(4))+('b40',),
                        tuple(f'b{i}{j}' for i in range(4) for j in range(4) if (i,j)!=(0,0))),
    }
    edits=[]
    for record,(pointer,fields,uses) in specs.items():
        starts=[i for i in range(len(keys)) if keys[i:i+3]==[record,'=','record']]
        if len(starts)!=1:
            fail('requires a verified monitor reply record')
        start,=starts
        end=keys.index('end',start)
        declarations=[i for i in range(start+3,end) if keys[i] in fields]
        references=[i+3 for i in range(len(keys)-3)
                    if keys[i:i+3]==[pointer,'^','.'] and keys[i+3] in fields]
        if tuple(keys[i] for i in declarations)!=fields or tuple(keys[i] for i in references)!=uses:
            fail('requires the measured monitor reply digit order')
        if any(f'digit{key[1:]}' in keys for key in fields):
            fail('requires unshadowed monitor reply digit names')
        edits.extend((tokens[i].start,tokens[i].end,f'Digit{keys[i][1:]}') for i in declarations+references)
    return edits


def status_edits(tokens):
    keys=[token.text.lower() for token in tokens]
    edits=[]
    for bit,code in ((3,12),(4,13)):
        pattern=(f'if regforpult . ard003xx [ 8 ] . {bit} then begin inc ( mescount ) ; '
                 f'armes [ mescount ] := {code} ; end ;').split()
        starts=[i for i in range(len(keys)) if keys[i:i+len(pattern)]==pattern]
        if len(starts)!=1:
            fail('requires a verified monitor status flag')
        start=starts[0]+1
        edits.append((tokens[start].start,tokens[start+7].end,
                      f'(RegForPult.arD003xx[8] and {1<<bit}) <> 0'))
    flags='if ssafetycircuit and not ixbt1 and not ixbt2 and not ssafetyplc and not msmanemerstop and not plc_emer_stop then'.split()
    sites=[i for i in range(len(keys)) if keys[i:i+len(flags)]==flags]
    if len(sites)!=1:
        fail('requires the single monitor diagnostic predicate')
    start=sites[0]+1
    formula=('(sSafetyCircuit = 1) and (ixBt1 = 0) and (ixBt2 = 0) and '
             '(sSafetyPLC = 0) and (msManEmerStop = 0) and (plc_Emer_Stop = 0)')
    edits.append((tokens[start].start,tokens[start+len(flags)-3].end,formula))
    return edits


def apply_project(prepared,inputs,applied,target,layout):
    selected=next((fix for fix in applied if fix['id']==FIX),None)
    if selected is None:
        return prepared
    if target!='STM32F767ZI' or layout!='goz-g2t':
        fail('requires the measured STM32F767ZI GOZ-G2T profile')
    from .frontend import tokenize
    from .preprocessor import replace_mapped_text

    index,=(i for i,path in enumerate(inputs) if str(path)==selected['source'])
    source,mapping=prepared[index]
    tokens=[token for token in tokenize(source,selected['source']) if token.kind not in ('comment','space')]
    edits=message_table_edits(tokens, row_count=22)+battery_storage_edits(tokens)
    edits+=command_byte_edits(tokens, monitor=True)+response_edits(tokens)+status_edits(tokens)
    updated=prepared.copy()
    updated[index]=replace_mapped_text(mapping,edits)
    return updated
