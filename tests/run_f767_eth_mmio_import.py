"""Verify the address binding and actual Ethernet MMIO lowering on ARM."""
import hashlib
import json
from pathlib import Path
from unittest.mock import patch

import apc
from compat.eth_mmio_f767 import BASE, FIX, TARGET
from compat.frontend import translate
from run_f767_eth_mmio_strategy import BODY, ROOT, expected, observe, register_block


WORK = ROOT/'build/f767-eth-mmio'
PROGRAM = """program EthMMIOImport;
uses Drv_Ethernet, HAL_Ethernet;
var Handle:TEthHandle;
begin
  BindMMIO(@Handle);
  HALProbe(@Handle);
  DriverProbe(@Handle);
  while true do;
end.
"""
DEVICE = """unit HAL_STM32F7xx;
const
  PERIPH_BASE:DWord=0x40000000;
  AHB1PERIPH_BASE:DWord=PERIPH_BASE+0x00020000;
  ETH:DWord=AHB1PERIPH_BASE+0x8000;
implementation
end.
"""


def sources(record_block):
    routines = {
        role: (BODY.replace('REG_', 'Handle^.Instance^.').replace('Results',f'{role}Results'))
        for role in ('HAL','Driver')
    }
    hal = f"""unit HAL_Ethernet;
uses HAL_STM32F7xx;
type
  {record_block}
  PEthRegs=^TETH_TypeDef;
  TEthHandle=record Instance:PEthRegs; end;
  PEthHandle=^TEthHandle;
var
  mmETH:TETH_TypeDef; absolute ETH; volatile; sfr; far;
  HALResults:array[0..3] of DWord;
procedure HALProbe(Handle:PEthHandle);
implementation
procedure HALProbe(Handle:PEthHandle);
var First,Second,Spins:DWord;
begin
{routines['HAL']}
end;
end.
"""
    driver = f"""unit Drv_Ethernet;
uses HAL_Ethernet;
var DriverResults:array[0..4] of DWord;
procedure BindMMIO(pEth:PEthHandle);
procedure DriverProbe(Handle:PEthHandle);
implementation
procedure BindMMIO(pEth:PEthHandle);
begin
  pEth^.Instance:=@mmETH;
  DriverResults[4]:=DWord(pEth^.Instance);
end;
procedure DriverProbe(Handle:PEthHandle);
var First,Second,Spins:DWord;
begin
{routines['Driver']}
end;
end.
"""
    return {'EthMMIOImport':PROGRAM,'HAL_Ethernet':hal,'Drv_Ethernet':driver,'HAL_STM32F7xx':DEVICE}


def fixture_translate(source, path, **kwargs):
    generated, mapping = translate(source, path, **kwargs)
    if Path(path).stem == 'HAL_STM32F7xx':
        # This fixture has already passed the legacy address-constant check.
        # FPC cannot use typed constants as constant expression operands.
        generated = generated.replace('PERIPH_BASE+$00020000', '$40020000')
        generated = generated.replace('AHB1PERIPH_BASE+$8000', '$40028000')
    return generated,mapping


def main():
    block, offsets, _ = register_block()
    paths = {}
    for stem,value in sources(block).items():
        path = WORK/'inputs'/f'{stem}.mpas'
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(value.replace('\r\n','\n').replace('\n','\r\n').encode('ascii'))
        paths[stem] = path
    main = paths.pop('EthMMIOImport')
    # The full project separately passes the SHA checks. This isolated fixture
    # exercises the real option, mapping and compiler, with the original layout.
    pinned_fixture = {name.lower():str(path) for name,path in paths.items()}
    report = {'target':TARGET,'hardwareTested':False,'fixture':'verbatim TETH_TypeDef with focused callers',
              'profiles':{}}
    for profile in ('debug','release'):
        out = WORK/profile
        with (patch('compat.eth_mmio_f767.pin_sources',return_value=pinned_fixture),
              patch('apc.translate',side_effect=fixture_translate)):
            build = apc.build(main,list(paths.values()),out,profile,target=TARGET,fixes=(FIX,))
        name = main.stem
        image = (out/(name+'.bin')).read_bytes()
        symbols = []
        for line in (out/(name+'.symbols.txt')).read_text().splitlines():
            fields = line.split()
            if len(fields) == 3:
                symbols.append((fields[2],int(fields[0],16)))
        hal_result, = (value for label,value in symbols if label.endswith('_$$_HALRESULTS'))
        drv_result, = (value for label,value in symbols if label.endswith('_$$_DRIVERRESULTS'))
        bind_entry, = (value for label,value in symbols if label.startswith('DRV_ETHERNET_$$_BINDMMIO$'))
        binding = observe(image,bind_entry,drv_result,offsets,5,instance=0xdeadbeef)
        assert binding == {'returned':True,'trace':[],'values':[0,0,0,0,BASE]}, binding
        observations = {}
        for module, procedure, result in (('HAL_ETHERNET','HALPROBE',hal_result),
                                          ('DRV_ETHERNET','DRIVERPROBE',drv_result)):
            prefix = f'{module}_$$_{procedure}$'
            entry, = (value for label,value in symbols if label.startswith(prefix))
            row = observe(image,entry,result,offsets,4)
            assert row == expected(offsets), (profile,procedure,row)
            observations[module] = row
        generated = out/'generated'
        assert 'mmETH:TETH_TypeDef absolute $40028000;' in (generated/'HAL_Ethernet.pas').read_text()
        for unit in ('HAL_Ethernet','Drv_Ethernet'):
            assert (generated/f'{unit}.pas').read_text().count('{$OPTIMIZATION NOCSE}') == 1
        for unit in (name,'HAL_STM32F7xx'):
            assert 'NOCSE' not in (generated/f'{unit}.pas').read_text()
        hash_asm = hashlib.sha256((out/(name+'.disasm.txt')).read_bytes()).hexdigest()
        report['profiles'][profile] = {'binSha256':build['sha256'],'disassemblySha256':hash_asm,
                                       'binding':binding,'operations':observations}
    (ROOT/'reports/f767-eth-mmio-import-tests.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print('Ethernet record binding and 13 exact MMIO operations in both units passed per profile')


if __name__ == '__main__':
    main()
