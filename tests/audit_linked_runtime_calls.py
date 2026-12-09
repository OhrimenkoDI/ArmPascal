"""Audit one linked runtime routine in two saved releases without compiling."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import runpy
import tempfile


ROOT = Path(__file__).resolve().parents[1]
F401 = ROOT/'build/goz-f401-hx711-sign/candidate/release'
F767 = ROOT/'build/goz-window-arm-compact-size-tcp-control-envelope-crc-input-crc-internet-checksum/release'
ROUTINE = 'MIKROSTRINGS_$$_MIKROSTRINGLENGTH$array_of_BYTE$$LONGWORD'
DIRECT_BRANCH = re.compile(
    r'^\s*([0-9a-f]+):\t([0-9a-f ]+)\t\s*bl(?:x)?(?:\.w)?\s+([0-9a-f]+)\s+<', re.M)
INSTRUCTION = re.compile(r'^\s*([0-9a-f]+):\t[0-9a-f ]+\t\s*(.+)$', re.M)


def audit(directory, backend, metrics, gnu):
    marker = directory/'build-result.json'
    stats = directory/'build-statistics.json'
    result = json.loads(marker.read_bytes())
    original = json.loads(stats.read_bytes())
    elf = directory/Path(result['elf']).name
    image = elf.with_suffix('.bin')
    sha = lambda file: hashlib.sha256(file.read_bytes()).hexdigest()
    inputs = (marker, stats, elf, image)
    hashes = {file:sha(file) for file in inputs}
    if result['status']!='passed' or result['profile']!='release':
        raise ValueError(f'Expected a saved Release in {directory}')
    if hashes[image]!=result['sha256'] or result['sha256']!=original['sha256']:
        raise ValueError(f'Saved image and statistics SHA-256 differ in {directory}')

    def run(tool, *args):
        return backend['checked']([gnu/f'arm-none-eabi-{tool}.exe',*args],directory)

    with tempfile.TemporaryDirectory() as temp:
        reconstructed = Path(temp)/image.name
        run('objcopy','-O','binary',elf.name,reconstructed)
        if sha(reconstructed)!=hashes[image]:
            raise ValueError(f'ELF reconstructs a different image in {directory}')

    current = metrics['extract'](result,run)
    def graph(data):
        return {f['address']:(f['name'],f['bytes'],f['instructionBytes'],f['calls'])
                for f in data['functions']}

    assert graph(current)==graph(original), f'Saved call graph differs in {directory}'
    routine, = (f for f in current['functions'] if f['name']==ROUTINE)
    start, size = routine['address'], routine['bytes']
    sites = {call['at']:f['name'] for f in current['functions'] for call in f['calls']
             if call['target']==start}
    disassembly = run('objdump','-d',elf.name)
    branches = {int(source,16):len(encoding.replace(' ',''))//2
                for source,encoding,target in DIRECT_BRANCH.findall(disassembly)
                if int(target,16)==start}
    assert sites.keys()==branches.keys(), f'JSON call sites differ from BL/BLX in {directory}'
    assert set(branches.values())=={4}, f'Unexpected direct call width in {directory}'
    body = [line for address,line in INSTRUCTION.findall(disassembly)
            if start<=int(address,16)<start+size]
    assert len(body)==21 and size==52, f'Unexpected baseline routine in {directory}'
    assert body[1]=='stmdb\tsp!, {r4, fp, lr}' and body[3].startswith('sub\tsp, #44')
    caller_candidates = [f for f in current['functions'] if f['name'].endswith('$_HX711SEND')]
    hx711_calls = None
    if caller_candidates:
        caller, = caller_candidates
        append, = (f for f in current['functions'] if f['name'].startswith('MIKROSTRINGS_$$___APCCONCATAPPEND$'))
        count = lambda source,target: sum(call['target']==target for call in source['calls'])
        hx711_calls = count(caller,append['address'])*count(append,start)+count(caller,start)
    assert hashes=={file:sha(file) for file in inputs}, f'Saved artifacts changed in {directory}'
    return {'directory':str(directory), 'imageSha256':hashes[image], 'elfSha256':hashes[elf],
            'flashBytes':result['flashBytes'], 'functions':len(current['functions']),
            'recordedBranchSites':sum(len(f['calls']) for f in current['functions']),
            'routineAddress':f'0x{start:08X}', 'routineBytes':size, 'routineStackBytes':56,
            'directCallBytes':sum(branches.values()), 'directSites':len(sites),
            'callers':{f'0x{address:08X}':sites[address] for address in sorted(sites)},
            'HX711SendLengthInvocations':hx711_calls, 'routineInstructions':body}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--f401', type=Path, default=F401)
    parser.add_argument('--f767', type=Path, default=F767)
    parser.add_argument('--output', type=Path, default=ROOT/'build/runtime-call-audit/results.json')
    args = parser.parse_args()
    base = ROOT/'vscode-arm-pascal/backend'
    backend = runpy.run_path(str(base/'arm_pascal.py'))
    metrics = runpy.run_path(str(base/'build_statistics.py'))
    gnu = Path(backend['tools']({'root':ROOT})['armGnuBin'])
    result = {target:audit(path.resolve(),backend,metrics,gnu)
              for target,path in (('F401',args.f401),('F767',args.f767))}
    def normalize(body):
        return [re.sub(r'\b[0-9a-f]{7,8}(?= <)', 'address', line) for line in body]

    assert normalize(result['F401']['routineInstructions'])==normalize(result['F767']['routineInstructions'])
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    for target,data in result.items():
        print(f"{target}: {data['directSites']} BL, {data['routineBytes']} B code and "
              f"{data['routineStackBytes']} B stack in {ROUTINE}")


if __name__=='__main__':
    main()
