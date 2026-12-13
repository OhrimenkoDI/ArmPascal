"""Build synthetic multi-unit RAM fixtures and inspect their ARM ELF files only."""
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import apc
from check_h743_regions import check, read_elf, require


NAME = 'BankProbe'
SIZE = 2048
CASES = {
    'd2': ('d2', 'd2'),
    'd3': ('d3', 'd3'),
    'd2-d3': ('d2', 'd3'),
    'mixed': ('d2', 'd2', 'd3', 'axi'),
}
BASES = {'d2': 0x30000000, 'd3': 0x38000000}


def fixture(work, banks):
    units = []
    writes = []
    for i, bank in enumerate(banks):
        unit = work/f'Store{i}.mpas'
        text = f"""unit Store{i};
var A{i}:array[0..{SIZE-1}] of Byte; section '.apc.sram_{bank}';
implementation
end.
"""
        unit.write_bytes(text.replace('\n', '\r\n').encode('ascii'))
        units.append(unit)
        # Leave one explicit reservation unreferenced to exercise --gc-sections.
        if i != 1:
            writes.append(f'A{i}[0]:={i+1};')
    source = work/(NAME+'.mpas')
    text = f"""program {NAME};
uses {', '.join(path.stem for path in units)};
var Ordinary:array[0..15] of DWord;
begin
  {' '.join(writes)}
  Ordinary[15]:=A0[0];
  A0[1]:=Byte(Ordinary[15]);
  while true do;
end.
"""
    source.write_bytes(text.replace('\n', '\r\n').encode('ascii'))
    return source, units


def verify(data, banks):
    expected = {bank: [SIZE]*banks.count(bank) for bank in sorted(set(banks))}
    # Includes the linker boundaries, object extents and NOBITS coverage by PT_LOAD.
    report = check(data, expected)
    _, sections, symbols, _ = read_elf(data)
    index = {s.name: s for s in sections}
    bss = index['.bss']
    for section in [bss, *(index['.apc.sram_'+key] for key in expected)]:
        require((section.kind, section.flags) == (8, 3), 'Expected NOBITS WA for '+section.name)
    ordinary, = [s for s in symbols if s.name.endswith('_$$_ORDINARY')]
    require(ordinary.index == bss.index and ordinary.size == 64, 'Ordinary array escaped .bss')
    require(0x24000000 <= bss.start <= ordinary.start and
            ordinary.start+64 <= bss.start+bss.size <= 0x24080000, 'Ordinary storage outside AXI')
    report['bss'] = dict(address=bss.start, bytes=bss.size, ordinary=ordinary.start)
    for bank, sizes in expected.items():
        require(report['regions'][bank]['segmentFlags'] == 6, 'Expected RW segment for '+bank)
        section = index['.apc.sram_'+bank]
        if bank == 'axi':
            data_section = index['.data']
            base = (data_section.start+data_section.size+31) & ~31
        else:
            base = BASES[bank]
        require((section.start, section.size) == (base, sum(sizes)), 'Unexpected layout for '+bank)
        expected_objects = {f'U_$STORE{i}_$$_A{i}' for i, region in enumerate(banks) if region == bank}
        objects = [s for s in symbols if s.index == section.index and s.size]
        require({s.name for s in objects} == expected_objects, 'Wrong unit mapped to '+bank)
        require(sorted(s.start for s in objects) == [base+i*SIZE for i in range(len(sizes))],
                'Unexpected object addresses in '+bank)
    return report


def main():
    root = Path(tempfile.mkdtemp(prefix='bank-sections-', dir=ROOT/'build'))
    print(root, flush=True)
    report = dict(hardwareTested=False, executed=False, cases={})
    for case, banks in CASES.items():
        work = root/case
        work.mkdir()
        source, units = fixture(work, banks)
        for mode in ('debug', 'release'):
            out = work/mode
            apc.build(source, units, out, mode, target='STM32H743VI')
            result = verify((out/(NAME+'.elf')).read_bytes(), banks)
            report['cases'][case+'/'+mode] = result
            print(case, mode, 'verified NOBITS WA', *result['regions'], '.bss', flush=True)
    (root/'verified.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
