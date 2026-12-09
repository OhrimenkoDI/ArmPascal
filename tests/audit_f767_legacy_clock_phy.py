"""Compare the F767 clock and Ethernet startup from verified archived artifacts."""
import json
from pathlib import Path
import re
import struct
import xml.etree.ElementTree as ET

from audit_f767_legacy_bench_archive import ARCHIVES, LISTINGS, SNAPSHOTS, TARGET, WORK
from audit_goz_window_clock import BIN_SHA256, LISTING_SHA256, REFERENCE, binary_word, verify_binary_instructions
from compat.corpus import sha, verify_snapshot
from compat.project import build_inputs, read_source


RCC_CR, RCC_PLLCFGR, RCC_CFGR = 0x40023800, 0x40023804, 0x40023808
WINDOW = {'name':'GOZWindow','bin':BIN_SHA256,'lst':LISTING_SHA256}
LOCATIONS = {
    'GOZ-Window': (0x08008AC4,0x08004E44,0x08004B36,0x08007E98),
    'GOZ-Shuttle': (0x08019F78,0x0800CAF4,0x08008186,0x080180B0),
    'GOZ-G2T': (0x08018F94,0x0800C85C,0x08008DF2,0x08018290),
}
HAL_SHA = 'fc1a98ded40db18096742ededd1b5c40ccb285c610e89b577ec0740edbd04319'
MASK_OFFSET = 0x208


def audit(project,archive):
    snapshot = SNAPSHOTS/project
    before = verify_snapshot(snapshot)
    stem = archive['name']
    cfg = snapshot/f'{stem}.cfg'
    path = REFERENCE if project=='GOZ-Window' else WORK/project/f'{stem}.bin'
    listing = LISTINGS/project/f'{stem}.lst'
    assert sha(path)==archive['bin'] and sha(listing)==archive['lst']
    data = path.read_bytes()
    text = listing.read_text(encoding='cp1251')
    ordinary = re.findall(r'^0x([0-9A-Fa-f]+)\s+0x([0-9A-Fa-f]+)[ \t]+(\S[^\r\n]*)',text,re.M)
    rows = {int(address,16):(opcode,operand) for address,opcode,operand in ordinary}
    _,_,_,metadata = build_inputs(snapshot/f'{stem}.mppar')
    registers = {}
    for value in ET.parse(cfg).findall('.//VAL'):
        address, raw = value.text.split(':')
        registers[int(address[1:],16)] = int(raw[1:],16)
    cr,pll,cfgr = (registers[address] for address in (RCC_CR,RCC_PLLCFGR,RCC_CFGR))
    sysclk = metadata['clockHz']
    table,hclk_literal,mco,rmii = LOCATIONS[project]
    values = (cr,pll,cfgr,3,sysclk//1000)
    assert data.count(struct.pack('<5I',*values))==1
    for index,value in enumerate(values):
        assert binary_word(data,table+index*4)==value
        assert int(rows[table+index*4][1][1:])==value
    mask = binary_word(data,table+MASK_OFFSET)
    assert mask==0x000FFFFF and binary_word(data,table+0x20c)==RCC_CR
    assert (cr & 0x01010000)==0x01010000 and (pll,cfgr,sysclk)==(0x29403604,0x9402,216_000_000)
    verify_binary_instructions(data,rows,{
        table+0x160:'AND\tR1, R2, R0, LSL #0', table+0x166:'STR\tR1, [R0, #0]',
        table+0x194:'AND\tR0, R0, #131072',
        table+0x19a:'BEQ\tL___Lib_System_F7xx_InitialSetUpRCCRCC2224',
        table+0x1c4:'BEQ\tL___Lib_System_F7xx_InitialSetUpRCCRCC2226',
        table+0x1d0:'AND\tR1, R0, #12',
        hclk_literal:'MOVW\tR11, #216',
        mco:'MOV\tR2, #100663296',mco+4:'MOV\tR1, #6291456',
        mco+12:'BL\t_HAL_RCC_MCOConfig+0',
        rmii:'MOV\tR1, #8388608',rmii+4:'STR\tR1, [R2, #0]',
        rmii+0x24:'MOVS\tR1, #0',rmii+0x26:'STRH\tR1, [R2, #0]',
    })
    ethernet = snapshot/'Ethernet'
    hal = ethernet/'HAL_Ethernet.mpas'
    driver = ethernet/'Drv_Ethernet.mpas'
    assert sha(hal)==HAL_SHA
    code,_ = read_source(driver)
    assert re.search(r'Init\.MediaInterface\s*:=\s*ETH_MEDIA_INTERFACE_RMII;',code)
    assert re.search(r'Init\.PhyAddress\s*:=\s*LAN8742A_PHY_ADDRESS;',code)
    assert before==verify_snapshot(snapshot) and sha(path)==archive['bin'] and sha(listing)==archive['lst']
    return {'nativeBinSha256':archive['bin'],'nativeListingSha256':archive['lst'],
            'cfgSha256':sha(cfg),'clockTableAddress':f'0x{table:08X}',
            'rccCr':f'0x{cr:08X}','rccCrBeforePllEnable':f'0x{cr&mask:08X}',
            'rccPllCfgr':f'0x{pll:08X}','rccCfgr':f'0x{cfgr:08X}',
            'hseBypass':bool(cr&0x40000),'clockSecurity':bool(cr&0x80000),
            'hseWaitBranch':f'0x{table+0x19a:08X}','nativeHclkMhz':sysclk//1_000_000,
            'phyMode':'RMII','phyAddress':0,'halSha256':HAL_SHA,
            'nativeMdcDivider':102,'nativeMcoNominalHz':sysclk//4}


def main():
    result = {name:audit(name,archive) for name,archive in {**ARCHIVES,'GOZ-Window':WINDOW}.items()}
    assert result['GOZ-Window']['hseBypass'] and result['GOZ-G2T']['hseBypass']
    assert not result['GOZ-Shuttle']['hseBypass'] and result['GOZ-Shuttle']['clockSecurity']
    (WORK/'clock-phy.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    for name,row in result.items():
        print(name,row['rccCr'],row['phyMode'],row['phyAddress'],row['hseWaitBranch'])


if __name__=='__main__':
    main()
