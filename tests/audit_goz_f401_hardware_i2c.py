"""Check the dormant hardware I2C write against the F401 CR1 layout."""

import json
from pathlib import Path
import re

from compat.corpus import verify_snapshot
from compat.frontend import tokenize
from compat.project import read_source
from run_systick_legacy import sha


ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT/'legacy-snapshots/autonomy-20261206/GozStend'
HARDWARE = SNAPSHOT/'uADXL345401.mpas'
TIM3 = SNAPSHOT/'uTim3DMA401.mpas'
HEADER = ROOT/'build/f401-irq-audit/stm32f401xc.h'
HEADER_SOURCES = ROOT/'tests/reference/f401-vector-sources.json'
LISTING = ROOT/'legacy-snapshots/listings-20261207/GozStend/F401.lst'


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
    result = {'status': 'passed static audit', 'i2c1Cr1Word': f'0x{word:08X}',
              'pe': 0, 'start': 0, 'alert': 1, 'nonzeroUpperHalfword': word >> 16,
              'dma1Stream7Assignments': ['I2C1_DR', 'TIM3_CCR3'], 'nativeRoutineInSavedListing': False,
              'hardwareAccessed': False, 'sourceHashes': {p.relative_to(ROOT).as_posix(): sha(p)
                                                         for p in (HARDWARE, TIM3, HEADER, HEADER_SOURCES, LISTING)}}
    (ROOT/'reports/goz-f401-hardware-i2c-audit.json').write_bytes((json.dumps(result, indent=2)+'\n').encode())
    print(result['status'], result['i2c1Cr1Word'], 'PE=0, START=0')


if __name__ == '__main__':
    main()
