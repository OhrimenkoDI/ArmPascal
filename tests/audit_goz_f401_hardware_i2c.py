"""Check the dormant hardware I2C write against the F401 CR1 layout."""

import json
from pathlib import Path
import re

from compat.corpus import verify_snapshot
from compat.frontend import tokenize
from compat.project import read_project, read_source
from run_systick_legacy import sha


ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT/'legacy-snapshots/autonomy-20261206/GozStend'
HARDWARE = SNAPSHOT/'uADXL345401.mpas'
SOFTWARE = SNAPSHOT/'uADXL345Soft.mpas'
TIM3 = SNAPSHOT/'uTim3DMA401.mpas'
HEADER = ROOT/'build/f401-irq-audit/stm32f401xc.h'
HEADER_SOURCES = ROOT/'tests/reference/f401-vector-sources.json'
LISTING = ROOT/'legacy-snapshots/listings-20261207/GozStend/F401.lst'
PROJECT = SNAPSHOT/'F401.mppar'
USART2 = SNAPSHOT/'-uUSART2DMA1p401.mpas'


def keys(path):
    raw, _ = read_source(path)
    return ' '.join(t.text.lower() for t in tokenize(raw) if t.kind not in ('comment','space'))


def main():
    verify_snapshot(SNAPSHOT)
    hard = keys(HARDWARE)
    start = hard.index('procedure i2c1_write_dma')
    stop = hard.index('procedure initadxl345', start)
    routine = hard[start:stop]
    assert 'addr := addr shl 1 ; dw := addr ; higher ( dw ) := cnt ;' in routine
    assert 'dma1_s7par := @ i2c1_dr ; dma1_s7m0ar := buf ; dma1_s7ndtr := cnt ;' in routine
    assert 'en_dma1_s7cr_bit := 1 ; i2c1_cr1 := dw ;' in routine
    assert 'dw . 13 := 1 ;' in routine and 'chsel0_dma1_s7cr_bit' not in hard
    assert 'dma1_s7par := @ tim3_ccr3 ;' in keys(TIM3)
    address = int(re.search(r'cadxl345 : byte = % ([01]+) ;', hard)[1], 2)
    count = int(re.search(r'i2c1_write_dma \( adxl345devaddr , @ adxl345page \[ - 1 \] , (\d+) \)', hard)[1])
    word = (address << 1) | (count << 16) | (1 << 13)
    pinned = json.loads(HEADER_SOURCES.read_bytes())['sources'][HEADER.name]['sha256']
    assert sha(HEADER) == pinned
    header = HEADER.read_text(encoding='ascii')
    enable = int(re.search(r'^#define I2C_CR1_PE_Pos\s+\((\d+)U\)', header, re.M)[1])
    start_bit = int(re.search(r'^#define I2C_CR1_START_Pos\s+\((\d+)U\)', header, re.M)[1])
    alert = int(re.search(r'^#define I2C_CR1_ALERT_Pos\s+\((\d+)U\)', header, re.M)[1])
    assert (word, enable, start_bit, alert) == (0x000720A6, 0, 8, 13)
    assert not word & ((1 << enable) | (1 << start_bit))
    inventory = json.loads((LISTING.parents[1]/'manifest.json').read_bytes())['files']
    entry, = [item for item in inventory if ROOT/item['snapshot'] == LISTING]
    assert sha(LISTING) == entry['sha256']
    assert '_I2C1_Write_DMA:' not in LISTING.read_text(encoding='cp1251')
    modules = [SNAPSHOT/name.replace('\\', '/') for name in read_project(PROJECT)['files']
               if name.lower().endswith('.mpas')]
    # RM0368 table 28: I2C1 RX DMA1 CH1 S0/S5; I2C1 TX DMA1 CH1 S6/S7.
    sources = {path.name: keys(path) for path in modules}
    stream_use = {stream: [name for name, source in sources.items()
                           if re.search(rf'dma1_(?:stream|s){stream}(?:[a-z][a-z0-9_]*)?\b', source)]
                  for stream in (0, 5, 6, 7)}
    assert stream_use == {0: [], 5: [TIM3.name], 6: [], 7: [HARDWARE.name, TIM3.name]}, stream_use
    assert USART2 not in modules and 'dma1_s6par := @ usart2_dr ;' in keys(USART2)
    assert 'i2c1_init_advanced ( 100000 , @ _gpio_module_i2c1_pb89 )' in hard
    assert 'sdao : sbit at gpioa_odr . 4 ;' in sources[SOFTWARE.name]
    assert 'sclo : sbit at gpioa_odr . 5 ;' in sources[SOFTWARE.name]
    raw, _ = read_source(HARDWARE)
    rx_select = dict(re.findall(r'CHSEL([0-2])_DMA1_S0CR_bit\s*:=\s*([01])', raw, re.I))
    assert rx_select == {'0': '0', '1': '1', '2': '0'}
    assert not re.search(r'\bchsel[0-2]_dma1_s0cr_bit\b', hard)
    result = {'status': 'passed static audit', 'i2c1Cr1Word': f'0x{word:08X}',
              'pe': 0, 'start': 0, 'alert': 1, 'nonzeroUpperHalfword': word >> 16,
              'dma1Stream7Assignments': ['I2C1_DR', 'TIM3_CCR3'], 'nativeRoutineInSavedListing': False,
              'requestMappingSource': 'https://www.st.com/resource/en/reference_manual/DM00096844.pdf#page=170',
              'manifestDma1NamedStreamUse': stream_use,
              'candidateI2C1Dma': {'rx': {'stream': 0, 'channel': 1}, 'tx': {'stream': 6, 'channel': 1}},
              'nonManifestStream6User': USART2.name, 'commentedOutRxStream0Channel': 2,
              'requestedI2C1': {'frequencyHz': 100000, 'scl': 'PB8', 'sda': 'PB9'},
              'softwareI2CPins': {'scl': 'PA5', 'sda': 'PA4'},
              'hardwareAccessed': False, 'sourceHashes': {p.relative_to(ROOT).as_posix(): sha(p)
                                                         for p in (PROJECT, *modules, USART2, HEADER, HEADER_SOURCES, LISTING)}}
    (ROOT/'reports/goz-f401-hardware-i2c-audit.json').write_bytes((json.dumps(result, indent=2)+'\n').encode())
    print(result['status'], result['i2c1Cr1Word'], 'PE=0, START=0')


if __name__ == '__main__':
    main()
