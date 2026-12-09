"""Pin typed GOZ-Window Ethernet constants used in other declarations."""

from .eth_mmio_f767 import MODULES, TARGET, pin_sources


FIX='goz-window-ether-constants'
DEVICE='hal_stm32f7xx'
OWNER='hal_ethernet'
VALUES={
    'syscfg_pmc_mii_rmii_sel_pos':'23',
    'syscfg_pmc_mii_rmii_sel_msk':'1 shl syscfg_pmc_mii_rmii_sel_pos',
    'syscfg_pmc_mii_rmii_sel':'syscfg_pmc_mii_rmii_sel_msk',
    'eth_max_packet_size':'1524',
    'eth_rx_buf_size':'eth_max_packet_size',
    'eth_tx_buf_size':'eth_max_packet_size',
    'eth_rxbufnb':'4',
    'eth_txbufnb':'4',
}
MAC_OFFSETS={'eth_mac_addr_hbase':0x40,'eth_mac_addr_lbase':0x44}


def fail(message):
    raise ValueError(f'FIX001: {FIX} {message}')


def locate(keys,clause):
    matches=[i for i,k in enumerate(keys) if k==clause[0] and keys[i:i+len(clause)]==clause]
    if len(matches)!=1:
        fail(f'requires the original {clause[0]} declaration')
    return matches[0]


def lower(tokens):
    keys=[t.text.lower() for t in tokens]
    if keys[:3]!=['unit',OWNER,';']:
        fail('requires the proven HAL_Ethernet unit')
    edits=[]
    for name,value in VALUES.items():
        clause=f'{name} : dword = {value} ;'.split()
        i=locate(keys,clause)
        last=i+len(clause)-2
        edits.extend(((tokens[i+1].start,tokens[i+2].end,''),
                      (tokens[i+4].start,tokens[i+4].start,'System.LongWord('),
                      (tokens[last].end,tokens[last].end,')')))
    for name,offset in MAC_OFFSETS.items():
        i=locate(keys,f'{name} : dword = eth_mac_base + 0x{offset:02x} ;'.split())
        edits.append((tokens[i+4].start,tokens[i+6].end,f'\u0024{0x40028000+offset:08X}'))
    return edits


def plan(inputs,texts):
    expected={name:MODULES[name] for name in (DEVICE,OWNER)}
    found=pin_sources(inputs,texts,expected,fail)
    from .frontend import tokenize
    for path,text in zip(inputs,texts):
        if str(path) not in found.values():
            continue
        tokens=[t for t in tokenize(text) if t.kind not in ('comment','space')]
        if str(path)==found[OWNER]:
            lower(tokens)
        else:
            keys=[t.text.lower() for t in tokens]
            for clause in ('periph_base : dword = 0x40000000 ;',
                           'ahb1periph_base : dword = periph_base + 0x00020000 ;',
                           'eth_base : dword = ahb1periph_base + 0x8000 ;',
                           'eth_mac_base : dword = eth_base ;'):
                locate(keys,clause.split())
    return {'id':FIX,'version':1,'stage':'frontend','source':found[OWNER],'sha256':MODULES[OWNER],
            'requirements':{found[DEVICE]:MODULES[DEVICE]},'behavior':'Preserve RMII configuration, MAC address offsets and DMA array bounds'}


def source_for_target(applied,target):
    source=next((row['source'] for row in applied if row['id']==FIX),None)
    if source is not None and target!=TARGET:
        fail(f'requires {TARGET}')
    return source
