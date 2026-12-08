"""Export an offline register catalog from checked ST CMSIS headers."""
import hashlib
import json
from pathlib import Path
import re
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT),str(ROOT/'tests')]
from audit_f401_serial_requirements import cmsis


def catalog(text):
    _, _, value = cmsis(text)
    types = {}
    for body, name in re.findall(r'typedef\s+struct\s*\{([^{}]*)\}\s*(\w+);', text, re.S):
        fields = []
        offset = 0
        for declaration in re.sub(r'/\*.*?\*/','',body,flags=re.S).split(';'):
            if not declaration.strip():
                continue
            parsed = re.fullmatch(r'\s*(?:(?:__IO|__I|__O|__IM|__OM|__IOM)\s+)?uint(8|16|32)_t\s+(\w+)(?:\[(\d+)\])?\s*',
                                  declaration)
            if not parsed:
                fields = []
                break
            width, field, count = parsed.groups()
            width = int(width)//8
            length = int(count or 1)
            offset = (offset+width-1)//width*width
            if not field.upper().startswith('RESERVED'):
                for index in range(length):
                    fields.append((field+('['+str(index)+']' if count else ''),offset+width*index,width))
            offset += width*length
        types[name] = fields
    names = {}
    for unit, name, macro in re.findall(r'^#define\s+(\w+)\s+\(\((\w+) \*\) (\w+)\)',text,re.M):
        if not types.get(name):
            continue
        prefix = re.sub(r'(DMA\d)_Stream(\d)',r'\1_S\2',unit)
        if prefix == unit:
            prefix += '_'
        base = value(macro)
        for field, offset, width in types[name]:
            names[prefix+field] = [base+offset,width]
    return names


def main():
    pinned = json.loads((ROOT/'tests/reference/f401-vector-sources.json').read_bytes())['sources']
    maps = {}
    for kind in ('xc','xe'):
        header = f'stm32f401{kind}.h'
        path = ROOT/'build/f401-irq-audit'/header
        assert hashlib.sha256(path.read_bytes()).hexdigest() == pinned[header]['sha256']
        maps[kind] = catalog(path.read_text(encoding='utf-8'))
        assert maps[kind]['TIM3_CR1'] == [0x40000400,4] and maps[kind]['USART1_BRR'] == [0x40011008,4]
        assert maps[kind]['DMA1_S7CR'] == [0x400260B8,4] and maps[kind]['GPIOA_IDR'] == [0x40020010,4]
    common = {name:entry for name,entry in maps['xc'].items() if maps['xe'].get(name) == entry}
    out = {'sources':{f'stm32f401{k}.h':pinned[f'stm32f401{k}.h'] for k in maps},
           'common':common, **{kind:{name:entry for name,entry in rows.items() if name not in common}
                              for kind,rows in maps.items()}}
    (ROOT/'compat/data/f401-sfr.json').write_bytes((json.dumps(out,separators=(',',':'),sort_keys=True)+'\n').encode())
    print({kind:len(rows) for kind,rows in maps.items()})


if __name__ == '__main__':
    main()
