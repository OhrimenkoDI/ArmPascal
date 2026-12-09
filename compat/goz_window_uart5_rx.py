"""Preserve the verified F767 UART5 RX DMA buffers and setup order."""

import hashlib

from .callback_project import Module
from .capacities import CapacityConstants
from .chararrays import char_arrays
from .ram_scopes import ScalarScopes


FIX = 'goz-window-uart5-rx'
G2T_FIX = 'goz-g2t-uart5-rx'
AERO_FIX = 'aero15t-uart5-rx'
TARGET = 'STM32F767ZI'
SOURCE_SHA = 'b3e3ab708e88b944e08cbc0a3d4b4a53b9ca0ffeafcebdb3b34478e6a154eede'
AERO_SOURCE_SHA = '9394a35afd0ff8ffc2aa9e0ffa828e3b2e86c896cd2ca6ac93fde8f6123699b1'
WINDOW_START = 0x2000EB94
BYTES, TRANSFERS = 130, 128
WINDOW_END = WINDOW_START + BYTES
G2T_WINDOW_START = 0x2000E4F6
AERO_WINDOW_START = 0x2000ADE5
BUFFER = 'uart5resivebuf'
SETUP = (
    'dma1_s0cr . circ := 1 ; dma1_s0m0ar := @ uart5resivebuf [ 0 ] ; '
    'dma1_s0ndtr := uart5lengthresivebuf ; uart5strbuf := 0 ; uart5endbuf := 0 ; '
    'dma1_s0cr . en := 1 ;'
).split()


def buffer_layout(dtcm_layout):
    address = {'goz-g2t': G2T_WINDOW_START, 'aero15t': AERO_WINDOW_START}.get(dtcm_layout, WINDOW_START)
    return address,BYTES,TRANSFERS


def plan(inputs,texts,*,fix=FIX):
    source_sha = AERO_SOURCE_SHA if fix == AERO_FIX else SOURCE_SHA
    owners = []
    for path,text in zip(inputs,texts):
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest()==source_sha:
            if raw.decode('cp1251')!=text:
                raise ValueError(f'FIX001: {fix} input changed during verification')
            owners.append(str(path))
    if len(owners)!=1:
        raise ValueError(f'FIX001: {fix} requires the original uUART5DMA SHA-256 {source_sha}')
    return {'id':fix,'version':1,'stage':'frontend','source':owners[0],'sha256':source_sha,
            'behavior':'Retain the archived UART5 RX DTCM buffer and ordered DMA1 Stream 0 setup'}


def source_for_target(applied,target,dtcm_layout=None):
    rows=[row for row in applied if row['id'] in (FIX,G2T_FIX,AERO_FIX)]
    if not rows:
        return None
    if len(rows)!=1:
        raise ValueError('FIX001: select only one UART5 RX DMA binding')
    row,=rows
    layout_fix = {'goz-g2t': G2T_FIX, 'aero15t': AERO_FIX}.get(dtcm_layout, FIX)
    if target!=TARGET or row['id']!=layout_fix:
        raise ValueError(f"FIX001: {row['id']} requires {TARGET} and its matched project layout")
    return row['source']


def lower(tokens,path,enabled,target,dtcm_layout=None):
    if not enabled:
        return [],set(),False
    from .frontend import CompatibilityError

    module = Module(tokens,path)
    keys = module.keys
    starts = [i for i,key in enumerate(keys) if key=='dma1_s0m0ar']

    def fail(i,reason):
        raise CompatibilityError(path,tokens[i],'MP045',reason)

    if target!=TARGET:
        fail(0,'The fixed UART5 RX binding requires STM32F767ZI')
    if module.name!='uuart5dma' or len(starts)!=1:
        fail(0,'The fixed UART5 RX binding requires uUART5DMA and one Stream 0 M0AR assignment')
    start = starts[0]-6
    end = start+len(SETUP)
    if start<0 or keys[start:end]!=SETUP:
        fail(starts[0],'The circular configuration, address, count, byte indices and enable must remain in their verified order')
    scopes = ScalarScopes(module,{'byte':'byte'},fail)
    routine = scopes.owners[start]
    body = scopes.bodies.get(routine)
    if not body or keys[routine]!='uart5dmainit' or not body[0]<start<end<=body[1]:
        fail(start,'UART5 RX Stream 0 setup must be in UART5DMAinit')
    storage = scopes.names.get(BUFFER,())
    if len(storage)!=1 or storage[0].storage!='module' or storage[0].declaration>=start:
        fail(start,'UART5 RX requires one directly declared module buffer')
    declaration = storage[0].declaration
    layout = char_arrays(tokens).get(declaration+2)
    if layout is None:
        fail(start,'UART5 RX requires a direct Char array')
    capacity, type_end, lower_bound = layout
    if capacity!=BYTES-1 or lower_bound!=0 or keys[type_end+1:type_end+2]!=[';']:
        fail(start,'UART5 RX requires 130 bytes of zero-based Char storage')
    for index in ('uart5strbuf','uart5endbuf'):
        bindings = scopes.names.get(index,())
        if len(bindings)!=1 or bindings[0].storage!='module' or bindings[0].kind!='byte':
            fail(start,'UART5 RX indices must be ordinary module bytes')
    try:
        count = CapacityConstants(tokens).expression(start+16,start+17)
    except ValueError as exc:
        fail(start+16,f'UART5 RX count must be statically known: {exc}')
    if count!=TRANSFERS:
        fail(start+16,'UART5 RX requires 128 transfers')
    buffer = tokens[declaration].text
    address,_,_=buffer_layout(dtcm_layout)
    control = 'System.PLongWord($40026010)^'
    edits = [
        (tokens[type_end].end,tokens[type_end].end,f' absolute ${address:08X}'),
        (tokens[start].start,tokens[start+4].end,f'{control} := {control} or $100'),
        (tokens[start+6].start,tokens[start+12].end,
         f'System.PLongWord($4002601C)^ := System.PtrUInt(@{buffer}[0])'),
        (tokens[start+14].start,tokens[start+16].end,f'System.PLongWord($40026014)^ := {count}'),
        (tokens[end-6].start,tokens[end-2].end,f'{control} := {control} or 1'),
    ]
    return edits,{tokens[start+9].start},True
