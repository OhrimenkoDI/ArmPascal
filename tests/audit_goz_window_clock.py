"""Cross-check GOZ-Window startup and Ethernet clock fields in CFG, listing, and flash."""

import json
from pathlib import Path
import re
import struct
import xml.etree.ElementTree as ET

from audit_aero15t_dtcm_startup import machine_bytes
from audit_goz_f767_uart2_rx_dma import BIN_SHA256, FLASH, LISTING, REFERENCE, ROOT
from compat.corpus import sha, verify_snapshot
from compat.project import read_source


PROJECT = ROOT / 'legacy-snapshots/autonomy-20261206/GOZ-Window'
WORK = ROOT / 'build/f767-window-clock-audit'
CFG = PROJECT / 'GOZWindow.cfg'
MPPAR = PROJECT / 'GOZWindow.mppar'
HAL_ETH = PROJECT / 'Ethernet/HAL_Ethernet.mpas'
LISTING_SHA256 = '5dbca3e6ff69acd4b8ed18e2c5bfd4c482c58c653faef5692b8716721921d2a7'
CLOCK_CELLS = {0x40023800:0x08008AC4, 0x40023804:0x08008AC8, 0x40023808:0x08008ACC}


def binary_word(data, address):
    return struct.unpack_from('<I',data,address-FLASH)[0]


def verify_binary_instructions(data, rows, wanted):
    for address, operand in wanted.items():
        opcode, instruction = rows[address]
        assert instruction == operand, (hex(address), instruction)
        end = address+len(opcode)//2
        assert machine_bytes(rows,address,end) == data[address-FLASH:end-FLASH]


def decode_registers(registers, sysclk):
    cr, pll, cfg = (registers[address] for address in CLOCK_CELLS)
    assert cr & 0x1050000 == 0x1050000
    assert pll & 0x400000 and cfg & 3 == 2
    m, n, p, q = pll & 63, (pll >> 6) & 511, 2 * (((pll >> 16) & 3)+1), (pll >> 24) & 15
    ahb_shift = (0,0,0,0,0,0,0,0,1,2,3,4,6,7,8,9)[(cfg>>4)&15]
    apb1_shift = (0,0,0,0,1,2,3,4)[(cfg>>10)&7]
    apb2_shift = (0,0,0,0,1,2,3,4)[(cfg>>13)&7]
    assert (m,n,p,q,ahb_shift,apb1_shift,apb2_shift) == (4,216,2,9,0,2,1)
    vco = sysclk*p
    hse = vco*m//n
    ahb = sysclk>>ahb_shift
    return {'hseBypass': True, 'hseHz': hse, 'pllM':m, 'pllN':n, 'pllP':p, 'pllQ':q,
            'pllVcoHz':vco, 'pllQHz':vco//q, 'sysclkHz':sysclk, 'hclkHz':ahb,
            'pclk1Hz':ahb>>apb1_shift, 'pclk2Hz':ahb>>apb2_shift, 'pa8McoHz':sysclk//4}


def main():
    before = verify_snapshot(PROJECT)
    assert sha(LISTING) == LISTING_SHA256 and sha(REFERENCE) == BIN_SHA256
    project, _ = read_source(MPPAR)
    sysclk = int(re.search(r'^Clock=(\d+)',project,re.M)[1])
    registers = {}
    for value in ET.parse(CFG).findall('.//VAL'):
        address, data = value.text.split(':')
        registers[int(address[1:], 16)] = int(data[1:],16)
    listing = LISTING.read_text(encoding='cp1251')
    ordinary = re.findall(r'^0x([0-9A-Fa-f]+)\s+0x([0-9A-Fa-f]+)[ \t]+(\S[^\r\n]*)',listing,re.M)
    rows = {int(address,16):(opcode,operand) for address,opcode,operand in ordinary}
    binary = REFERENCE.read_bytes()
    for register, location in CLOCK_CELLS.items():
        assert int(rows[location][1][1:]) == binary_word(binary, location) == registers[register]
    assert binary_word(binary,0x08008AD0) == 3
    assert binary_word(binary,0x08008AD4) * 1000 == sysclk
    assert binary_word(binary,0x08008CC4) == 0x40023804
    assert binary_word(binary,0x08008CC8) == 0x40023808
    verify_binary_instructions(binary,rows,{
        0x08008CD6:'BL\t134252688',
        0x08008C16:'BL\t__Lib_System_F7xx_EnableOverdriveMode+0',
        0x08008C1C:'STR\tR4, [R0, #0]', 0x08008C20:'STR\tR3, [R0, #0]',
        0x08008C5E:'BEQ\tL___Lib_System_F7xx_InitialSetUpRCCRCC2224',
        0x08008C88:'BEQ\tL___Lib_System_F7xx_InitialSetUpRCCRCC2226',
        0x08008C94:'AND\tR1, R0, #12',
        0x08004E44:'MOVW\tR11, #216',
        0x08004B36:'MOV\tR2, #100663296', 0x08004B3A:'MOV\tR1, #6291456',
        0x08004B42:'BL\t_HAL_RCC_MCOConfig+0',
        0x08001C58:'MOV\tR1, #123731968',
    })
    rates = decode_registers(registers,sysclk)
    assert (rates['hseHz'], rates['hclkHz'], rates['pclk1Hz'], rates['pclk2Hz'], rates['pa8McoHz']) == (
        8000000,216000000,54000000,108000000,54000000)
    delay = {}
    for milliseconds, first in ((1,0x08004EB2),(4095,0x080051C8)):
        movw, movt = (rows[address][1] for address in (first,first+4))
        low, high = (int(instruction.split('#')[1]) for instruction in (movw,movt))
        delay[milliseconds] = (high << 16) | low
        assert delay[milliseconds] == milliseconds*(sysclk//1000)-6
        verify_binary_instructions(binary,rows,{first:movw, first+4:movt,
                                  first+8:'SUBS\tR7, R7, #1'})
    eth, _ = read_source(HAL_ETH)
    assert 'RMII_REF_CLK ----------------------> PA1' in eth
    assert 'HAL_RCC_MCOConfig(RCC_MCO1, RCC_MCO1SOURCE_PLLCLK, RCC_MCODIV_4);' in eth
    report = {'configSha256':sha(CFG),'projectSha256':sha(MPPAR),'listingSha256':LISTING_SHA256,'binSha256':BIN_SHA256,
              'registers':registers,'nominalClock':rates,'nativeDelayIterations':delay,'hardwareTested':False}
    assert before == verify_snapshot(PROJECT) and sha(REFERENCE) == BIN_SHA256
    WORK.mkdir(parents=True,exist_ok=True)
    (WORK/'archive.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(rates)


if __name__ == '__main__':
    main()
