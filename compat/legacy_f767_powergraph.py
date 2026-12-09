"""Bind the pinned STM32F767 PowerGraph packet layouts."""
from hashlib import sha256

from .eth_mmio_f767 import pin_sources


FIX = 'legacy-f767-powergraph'
TARGET = 'STM32F767ZI'
MODULE = 'upowergraphudp'
DIGESTS = {
    'Aero15t': '6b48f2354f38efb78fc1db3e210027134e3784ed59683bc01087a5bc8693852c',
    'GOZ-Shuttle': '8d88a57e39bdeb3bb06087d6741c02432c6d46f3fbd9a9d1cbf5c77d7159176a',
    'GOZ-G2T': 'c149d290ca2ae19ff12d853878b45fc336ff09290d35c364283984186714fa57',
}
RECORD = ('tpwdata = record head : array [ 0 .. 3 ] of byte ; mask : dword ; '
          'ardata : array [ 0 .. 31 ] of integer ; end ;').split()
BUFFER = 'pgbuf : array [ - 4 * 2 .. 32 * 2 - 1 + 4 ] of byte ;'.split()
LAYOUT = 'pwdata : tpwdata ;'.split()
HEADER_COPY = 'memcpy ( @ pgbuf , @ pwdata . head , 4 + 4 ) ;'.split()
CRC_LOOP = ('for i := - 8 to pgbufcou - 1 do begin crc32 := ( crc32 shr 8 ) '
            'xor table [ pgbuf [ i ] xor lo ( crc32 ) ] ; end ; crc32 := not crc32 ;').split()
CRC_COPY = 'memcpy ( @ pgbuf [ i + 1 ] , @ crc32 , 4 ) ;'.split()
OUTPUT = ('pgbufcou := pgbufcou + 8 + 4 ; sendudpdata ( vpowergraph_mak , '
          'vpowergraph_ip , 31078 , 31079 , @ pgbuf , pgbufcou ) ; pgresetdata ( ) ;').split()
TEST_BIT = 'for i := 0 to 31 do begin if testbit ( pwdata . mask , i ) then begin'.split()
HEADER_BYTES = 'ADCO'


def fail(reason):
    raise ValueError(f'FIX001: {FIX} {reason}')


def plan(inputs, texts):
    candidates = [path for path in inputs if path.stem.casefold() == MODULE]
    if len(candidates) != 1:
        fail('requires exactly one uPowerGraphUDP source')
    digest = sha256(candidates[0].read_bytes()).hexdigest()
    project = next((name for name, known in DIGESTS.items() if known == digest), None)
    if project is None:
        fail('requires an unchanged uPowerGraphUDP source from a verified project')
    pinned = pin_sources(inputs, texts, {MODULE: digest}, fail)
    return {'id':FIX,'stage':'frontend','version':1,'project':project,'source':pinned[MODULE],
            'sha256':digest,'behavior':'Preserve the measured PowerGraph header, data and CRC addresses'}


def edits_for(tokens, *, project=None):
    keys = [token.text.casefold() for token in tokens]
    if keys[:3] != ['unit',MODULE,';'] or 'pgheaderbytes' in keys:
        fail('requires the pinned unit and an unshadowed header field name')

    def locate(pattern):
        slots = [i for i in range(len(keys)) if keys[i:i+len(pattern)]==pattern]
        if len(slots)!=1:
            fail('requires the exact PowerGraph declaration or operation '+ ' '.join(pattern))
        return slots[0]

    declaration = locate(RECORD)
    locate(BUFFER)
    locate(LAYOUT)
    locate(TEST_BIT)
    head_copy = locate(HEADER_COPY)
    crc_loop = locate(CRC_LOOP)
    crc_copy = locate(CRC_COPY)
    output = locate(OUTPUT)
    if not declaration < head_copy < crc_loop < crc_copy < output:
        fail('requires the original header, CRC and output order')

    edits = []

    def replace(first, past_last, value):
        edits.append((tokens[first].start,tokens[past_last-1].end,value))

    if project == 'Aero15t':
        cycle = locate('cpgcyclecount = cpgcycle / csypercycle ;'.split())
        replace(cycle+3,cycle+4,' div ')

    replace(declaration+3,declaration+4,'PGHeaderBytes')
    replace(head_copy+3,head_copy+4,'PGbuf[-8]')
    replace(head_copy+6,head_copy+9,'PWData')
    replace(crc_copy+5,crc_copy+8,'PGbufCou')
    buffer_arg = output+OUTPUT.index('@')+1
    replace(buffer_arg,buffer_arg+1,'PGbuf[-8]')
    header_fields = {declaration+3, head_copy+8}
    for index, character in enumerate(HEADER_BYTES):
        init = locate(['pwdata','.','head','[',str(index),']',':=',repr(character.lower()),';'])
        header_fields.add(init+2)
        replace(init+2,init+3,'PGHeaderBytes')
        replace(init+7,init+8,str(ord(character)))
    if {i for i,key in enumerate(keys) if key=='head'}!=header_fields:
        fail('requires that all references to the original header field are checked')
    return edits


def prepare_project(prepared, inputs, applied, target):
    selected = next((fix for fix in applied if fix['id']==FIX), None)
    if selected is None:
        return prepared
    if target != TARGET:
        fail(f'requires {TARGET}')
    from .frontend import tokenize
    from .preprocessor import replace_mapped_text

    index = next(i for i,path in enumerate(inputs) if str(path)==selected['source'])
    source, mapping = prepared[index]
    tokens = [token for token in tokenize(source,selected['source']) if token.kind not in ('comment','space')]
    result = prepared.copy()
    result[index] = replace_mapped_text({**mapping,'text':source},edits_for(tokens,project=selected['project']))
    return result
