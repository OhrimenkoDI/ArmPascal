"""Recover the display resources as read-only Pascal arrays from the board SDK."""
import hashlib
import json
import re
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BSP = ROOT.parent/'MiniSTM32H7xx/SDK/HAL/STM32H743/03-LCD_Test/Drivers/BSP/ST7735'


def recover(output, panel):
    source_files = {}
    snapshots = output/'lcd-source'
    snapshots.mkdir(exist_ok=True)

    def array(file, name):
        source = BSP/file
        data = source.read_bytes()
        (snapshots/file).write_bytes(data)
        source_files[str(source)] = hashlib.sha256(data).hexdigest()
        text = re.sub(rb'/\*.*?\*/|//[^\r\n]*', b'', data, flags=re.S)
        match = re.search(rb'\b'+name.encode('ascii')+rb'(?:\[\d*\])+\s*=\s*\{(.*?)\};', text, re.S)
        if not match:
            raise ValueError(f'Cannot read LCD resource {name} in {file}.')
        return bytes(int(token, 16) for token in re.findall(rb'0[xX][0-9a-fA-F]+', match[1]))

    width, height = (160, 80) if panel == 0 else (128, 160)
    suffix = f'{width}_{height}'
    bitmap = array(f'logo_{suffix}.c', f'WeActStudiologo_{suffix}')
    offset, = struct.unpack_from('<I', bitmap, 10)
    source_width, source_height, planes, depth, compression = struct.unpack_from('<iiHHI', bitmap, 18)
    masks = struct.unpack_from('<III', bitmap, 54)
    if (bitmap[:2] != b'BM' or (source_width, planes, depth, compression) != (width, 1, 16, 3)
            or masks != (0xf800, 0x07e0, 0x001f) or source_height < height
            or len(bitmap) < offset + width*source_height*2):
        raise ValueError(f'Unexpected format of LCD logo {suffix}.')
    top = (source_height - height)//2
    stride = width*2
    pixels = bytearray()
    for row in range(top, top+height):
        start = offset + (source_height - 1 - row)*stride
        for i in range(start, start+stride, 2):
            pixels.extend((bitmap[i+1], bitmap[i]))

    values = [('asc2_1206', array('font.h', 'asc2_1206')),
              ('asc2_1608', array('font.h', 'asc2_1608')), ('WeActStudioLogo', pixels)]
    if [len(data) for _, data in values[:2]] != [95*12, 95*16]:
        raise ValueError('Unexpected LCD font layout.')
    lines = ['unit lcd_resources;', '{$mode objfpc}{$H-}{$J-}', 'interface', 'const']
    for name, data in values:
        rows = [','.join(f'${byte:02X}' for byte in data[i:i+24])
                for i in range(0, len(data), 24)]
        lines += [f'  {name}: array[0..{len(data)-1}] of Byte = (',
                  ',\r\n'.join('    '+row for row in rows), '  );']
    lines += ['implementation', 'end.', '']
    (output/'lcd_resources.pas').write_bytes('\r\n'.join(lines).encode('ascii'))
    (snapshots/'SHA256.json').write_text(json.dumps(source_files, indent=2)+'\n', encoding='utf-8')
