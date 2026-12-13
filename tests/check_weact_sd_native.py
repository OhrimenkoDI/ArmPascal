"""Verify the editor's 04-SD_Test commands and each linked native application."""
import json
from pathlib import Path
import re
import struct
import subprocess
import sys
import hashlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'notepadpp-arm-pascal'))
import mini_h743 as editor
import project


def verify_sd(image, listing, code):
    assert 'W25Q' not in listing and 'SDUSBPOLL' in listing and 'SDSTART' in listing
    assert 'SDATTACH' in listing
    return {}


def verify_native(example, work, verify):
    if not __debug__:
        raise RuntimeError('Assertions required')
    results = []
    for folder, target in [(editor.EXAMPLES,'STM32H743VI'),(editor.H750_EXAMPLES,'STM32H750VB')]:
        path = folder/example/'arm-pascal.json'
        config = project.load(path)
        editor.validate(path,config)
        assert config['target'] == target and 'HSI 64' in editor.clock_summary(path,config)
        assert (path.parent/config['source']).resolve() in editor.example_sources()
        for profile in ['debug','release']:
            out = work/target/profile
            subprocess.run(editor.command(path,config,profile,out),cwd=ROOT,check=True)
            result = json.loads((out/'build-result.json').read_bytes())
            image = (out/'arm_pascal.bin').read_bytes()
            listing = (out/'arm_pascal.symbols.txt').read_text()
            tick, = struct.unpack_from('<I',image,60)
            assert f'{tick & ~1:08x} T APC_ENTRY_15' in listing and tick & 1
            handler, = re.findall(r'^([0-9a-f]{8}) T APC_ISR_15$', listing, re.M)
            code = (out/'arm_pascal.disasm.txt').read_text()
            wrapper = code.split(f'{tick & ~1:08x} <APC_ENTRY_15>:',1)[1].split('\n\n',1)[0]
            assert re.search(r'\bbl\s+'+handler.lstrip('0')+r'\s',wrapper)
            assert re.search(r'\bbl\s+\w+ <[^>]+HAL_INCTICK>',code)
            assert 'BOTRECEIVE' in listing and 'USB_INIT' in listing
            assert result['target'] == target and result['profile'] == profile
            assert result['variant'] == example and result['status'] == 'passed'
            assert result['sha256'] == hashlib.sha256(image).hexdigest()
            details = verify(image, listing, code)
            assert len(image) <= (0x200000 if target == 'STM32H743VI' else 0x20000)
            results.append(dict(target=target,profile=profile,flashBytes=result['flashBytes'],
                                staticRamBytes=result['staticRamBytes'],tick=hex(tick),
                                binSha256=result['sha256'], **details))
    (work/'verified.json').write_bytes((json.dumps(results,indent=2)+'\n').encode())
    return results


if __name__ == '__main__':
    verify_native('04-SD_Test', ROOT/'build/weact-sd-native', verify_sd)
