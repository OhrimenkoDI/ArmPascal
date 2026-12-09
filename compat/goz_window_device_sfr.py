"""Bind only the measured F767 registers used by the GOZ-Window UARTs and timers."""

import json
from pathlib import Path

from .eth_mmio_f767 import TARGET,pin_sources


FIX='goz-window-device-sfr'
SHUTTLE_FIX='goz-shuttle-uart2-sfr'
G2T_FIX='goz-g2t-serial-sfr'
SHUTTLE_ROLE='shuttle-uusart2dma'
SHUTTLE_UART_SHA='5334a7f662a8c1a0ce549d6ac9ee389bce63a2a9eb5c48a73b91ec5e29f24c7e'
UNIT='APCGozWindowSFR'
DATA=json.loads((Path(__file__).with_name('data')/'f767-goz-sfr.json').read_bytes())
WRITE_ONE={'dma1_hifcr','dma1_lifcr','usart2_icr','uart5_icr','usart2_rqr','uart5_rqr'}


def fail(message):
    raise ValueError(f'FIX001: {FIX} {message}')


def plan(inputs,texts):
    expected={name:spec['sha256'] for name,spec in DATA['modules'].items()}
    modules=pin_sources(inputs,texts,expected,fail)
    return {'id':FIX,'version':1,'stage':'frontend','source':modules['gozwindow'],'sha256':expected['gozwindow'],
            'modules':{path:name for name,path in modules.items()},
            'behavior':'Bind the verified USART, DMA and timer words and use write-one commands for DMA/USART flags'}


def plan_shuttle(inputs,texts):
    module='uusart2dma'
    selected=pin_sources(inputs,texts,{module:SHUTTLE_UART_SHA},fail)
    return {'id':SHUTTLE_FIX,'version':1,'stage':'frontend','source':selected[module],
            'sha256':SHUTTLE_UART_SHA,'modules':{selected[module]:SHUTTLE_ROLE},
            'behavior':'Bind the verified Shuttle USART2 and its two DMA streams'}

def plan_g2t(inputs,texts):
    expected={name:DATA['modules'][name]['sha256'] for name in ('uuart5dma','uusart2dma')}
    selected=pin_sources(inputs,texts,expected,fail)
    return {'id':G2T_FIX,'version':1,'stage':'frontend','source':selected['uuart5dma'],
            'sha256':expected['uuart5dma'],'modules':{path:f'g2t-{name}' for name,path in selected.items()},
            'behavior':'Bind the verified G2T UART5 and USART2 register words and DMA channels'}


def roles_for_target(applied,target):
    roles={}
    for selected in applied:
        if selected['id'] not in (FIX,SHUTTLE_FIX,G2T_FIX):
            continue
        if target!=TARGET:
            fail(f'requires {TARGET}')
        if roles.keys() & selected['modules'].keys():
            fail('multiple SFR mappings for the same source')
        roles.update(selected['modules'])
    return roles


def render():
    lines=[f'unit {UNIT};','{$mode objfpc}','interface','var']
    lines.extend(f'  Reg_{name}: System.LongWord absolute \u0024{address:08X};'
                 for name,address in DATA['registers'].items())
    lines.extend(('implementation','end.',''))
    return '\r\n'.join(lines).encode('ascii')


def lower(tokens,role,previous_edits):
    module='uusart2dma' if role==SHUTTLE_ROLE else role.removeprefix('g2t-')
    spec=DATA['modules'][module]
    keys=[t.text.lower() for t in tokens]
    if keys[1]!=module or keys[0] not in ('unit','program'):
        fail('source does not match the verified device module')
    overlaps=[(first,last) for first,last,_ in previous_edits if first<last]
    edits=[]
    approved_members=set()
    registers=DATA['registers']
    for i,name in enumerate(keys):
        if name not in spec['registers'] and name not in spec['aliases']:
            continue
        token=tokens[i]
        if any(first<=token.start<last for first,last in overlaps):
            continue
        if keys[i-1] in ('.','^'):
            continue
        binding=spec['aliases'].get(name)
        stop=i+1
        if binding is None and keys[stop:stop+1]==['.']:
            binding=spec['fields'].get(name+'.'+keys[stop+1])
            if binding is None:
                fail(f'unverified field {name}.{keys[stop+1]} on line {token.line}')
            approved_members.add(tokens[stop+1].start)
            stop+=2
        if binding is None:
            if keys[i-1]=='@':
                edits.append((tokens[i-1].start,token.end,f'\u0024{registers[name]:08X}'))
            else:
                edits.append((token.start,token.end,f'{UNIT}.Reg_{name}'))
                if name.endswith('m0ar') and keys[stop:stop+2]==[':=','p1']:
                    value=tokens[stop+1]
                    edits.append((value.start,value.end,'System.PtrUInt(p1)'))
            continue
        register,bit=binding
        value=f'{UNIT}.Reg_{register}'
        if keys[stop:stop+1]==[':=']:
            assigned=keys[stop+1]
            if assigned not in ('0','1'):
                fail(f'expected literal bit value on line {token.line}')
            mask=f'\u0024{1<<bit:08X}'
            if (role==SHUTTLE_ROLE or role.startswith('g2t-')) and register in ('usart2_isr','uart5_isr'):
                peripheral=register.removesuffix('_isr')
                if name not in (f'tc_{peripheral}_isr_bit',f'idle_{peripheral}_isr_bit') or assigned!='0':
                    fail('requires a verified UART flag clear')
                register=f'{peripheral}_icr'
                value=f'{UNIT}.Reg_{register}'
                assigned='1'
            if register in WRITE_ONE:
                if assigned!='1':
                    fail(f'expected a write-one command on line {token.line}')
                expression=mask
            else:
                expression=f'{value} or {mask}' if assigned=='1' else f'{value} and not System.LongWord({mask})'
            edits.append((token.start,tokens[stop+1].end,f'{value} := {expression}'))
        elif register not in WRITE_ONE:
            result = f'(({value} shr {bit}) and 1)'
            if (register, bit) in {('tim1_sr', 0), ('tim4_sr', 0)}:
                result = f'({result} <> 0)'
            edits.append((token.start,tokens[stop-1].end,result))
        else:
            fail(f'cannot read a write-one bit on line {token.line}')
    return edits,approved_members
