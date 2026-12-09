"""Account for the GOZ-Shuttle BIN size using its linked machine-code listings."""

import argparse
from bisect import bisect_right
from collections import Counter
import json
from pathlib import Path
import re

import apc
from compat.corpus import sha
from run_f767_shuttle_pwm import EXPECTED, LISTING, REFERENCE, TARGET


FLASH = TARGET.flash_base
RELEASE = apc.ROOT / 'build/goz-shuttle-arm/release'
OUT = apc.ROOT / 'build/f767-shuttle-image-size'
MPARM_ROUTINE = re.compile(r'^(0x[\dA-Fa-f]+)\s+\[(\d+)\]\s+(\S+)', re.M)
MPARM_INSN = re.compile(r'^(0x[\dA-Fa-f]+)\t0x([A-Fa-f\d]{4}|[A-Fa-f\d]{8})[ ]+'
                        r'([A-Z][A-Z0-9._]*)(?=\s|$)\s*(.*)')
GNU_INSN = re.compile(r'^\s*([0-9a-f]+):\t([0-9a-f ]+)\t\s*([a-z][a-z0-9.]*)(?:\s+(.*))?$')
HOTSPOTS = {
    'MainCycle': ('_MainCycle', 'UMAINCYCLE_$$_MAINCYCLE'),
    'Trans485': ('_Trans485', 'UTRANSLATE_$$_TRANS485$CHAR$$BYTE'),
    'TrackFind': ('_TrackFind', 'UTRACK_$$_TRACKFIND$$LONGBOOL'),
    'FindLighthouse': ('_FindLighthouse', 'ULIGHTHOUSE_$$_FINDLIGHTHOUSE$TARSTAR'),
    'TCP_Process': ('Drv_Ethernet_TCP_Process', 'DRV_ETHERNET_$$_TCP_PROCESS$TETH_PKTS$PETH_CONFIG'),
    'FindCamHouse': ('_FindCamHouse', 'UNAVICAM_$$_FINDCAMHOUSE$TGLS621$BYTE$$LONGBOOL'),
    'TransMitData': ('_TransMitData', 'UMITSUBISHI_$$_TRANSMITDATA$BYTE'),
    'SetMainVar': ('_SetMainVar', 'UDRIVEFUNMIT_$$_SETMAINVAR'),
    'SetGetInOut': ('_SetGetInOut', 'UPERF_$$_SETGETINOUT'),
}


def archive_functions(image, listing):
    assembly, locations = listing.split('//** Routines locations **', 1)
    routines, _ = locations.split('//** Variables locations **', 1)
    functions = {int(address, 16): {'name': name, 'address': int(address, 16), 'bytes': int(size),
                                   'instructionBytes': 0, 'calls': []}
                 for address, size, name in MPARM_ROUTINE.findall(routines)}
    starts = sorted(functions)
    names = {row['name'].casefold(): address for address,row in functions.items()}
    for first, last in zip(starts, starts[1:]+[FLASH+len(image)]):
        assert FLASH <= first < first+functions[first]['bytes'] <= last

    seen = set()
    count = 0
    for line in assembly.splitlines():
        match = MPARM_INSN.match(line)
        if not match:
            continue
        address_text, opcode, mnemonic, operands = match.groups()
        address = int(address_text, 16)
        raw = bytes.fromhex(opcode)
        width = len(raw)
        decoded = b''.join(raw[i:i+2][::-1] for i in range(0,width,2))
        assert address not in seen and FLASH <= address < FLASH+len(image)
        assert image[address-FLASH:address-FLASH+width] == decoded, (hex(address), opcode)
        seen.add(address)
        count += width
        index = bisect_right(starts,address)-1
        if index < 0:
            continue
        owner = functions[starts[index]]
        if address >= owner['address']+owner['bytes']:
            continue
        owner['instructionBytes'] += width
        if mnemonic in ('BL','BLX'):
            target = operands.strip().split()[0].split('+')[0].casefold()
            owner['calls'].append({'target':names.get(target), 'kind':'direct' if target in names else 'indirect'})
    return functions, count, len(seen)


def size_ledger(image, functions, instruction_bytes):
    span = sum(item['bytes'] for item in functions.values())
    inside = sum(item['instructionBytes'] for item in functions.values())
    outside = instruction_bytes-inside
    return {'bin': len(image), 'routineRegions':span, 'instructions':instruction_bytes,
            'dataAndPadding':len(image)-instruction_bytes, 'functionInstructions':inside,
            'functionDataAndPadding':span-inside, 'outsideFunctionInstructions':outside,
            'outsideFunctionDataAndPadding':len(image)-span-outside}


def own_call_closure(functions, root_names):
    edges = {address:{call['target'] for call in row['calls']
                      if call['kind']=='direct' and call.get('target') in functions}
             for address,row in functions.items()}
    roots = {address for address,row in functions.items() if row['name'] in root_names}
    assert len(roots)==len(root_names)
    reachable = roots.copy()
    while True:
        targets = {target for address in reachable for target in edges[address]}
        if targets <= reachable:
            break
        reachable.update(targets)
    exclusive = reachable.copy()
    while True:
        shared = {target for address in edges.keys()-exclusive for target in edges[address]} - roots
        if not (shared & exclusive):
            break
        exclusive.difference_update(shared)
    return {
        'reachableBytes':sum(functions[address]['bytes'] for address in reachable),
        'exclusiveBytes':sum(functions[address]['bytes'] for address in exclusive),
        'exclusiveInstructionBytes':sum(functions[address]['instructionBytes'] for address in exclusive),
        'exclusive':[r['name'] for r in sorted((functions[address] for address in exclusive),
                                               key=lambda item:-item['bytes'])],
    }


def main_cycle_counts(native, modern, disassembly):
    counts = Counter()
    start = modern['address']
    stop = start+modern['bytes']
    for line in disassembly.splitlines():
        match = GNU_INSN.match(line)
        if not match:
            continue
        address, _, mnemonic, operand = match.groups()
        if start <= int(address,16) < stop and mnemonic.split('.')[0] in ('bl','blx'):
            target = re.search(r'<([^>]+)>',operand or '')
            counts[target[1] if target else operand] += 1
    return {'mparmCalls':len(native['calls']), 'armPascalCalls':sum(counts.values()),
            'ramBitReads':sum(n for name,n in counts.items() if 'APCREADRAMBIT' in name),
            'ramBitWrites':sum(n for name,n in counts.items() if 'APCWRITERAMBIT' in name),
            'timerCounterEnableCalls':sum(n for name,n in counts.items() if
                                          re.search(r'APCF767(?:SET)?TIMER\d+COUNTERENABLED',name))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--release', type=Path, default=RELEASE)
    options = parser.parse_args()
    folder = options.release
    candidate_file = folder/'G3D.bin'
    stats = json.loads((folder/'build-statistics.json').read_bytes())
    build = json.loads((folder/'build-result.json').read_bytes())
    assert build['status']=='passed' and build['target']==TARGET.name and build['profile']=='release'
    assert stats['sha256']==build['sha256']==sha(candidate_file)
    assert sha(REFERENCE)==EXPECTED['bin'] and sha(LISTING)==EXPECTED['lst']
    archive = REFERENCE.read_bytes()
    candidate = candidate_file.read_bytes()
    listing = LISTING.read_text(encoding='cp1251')
    disassembly = (folder/'G3D.disasm.txt').read_text(encoding='utf-8')
    archived, count, mnemonics = archive_functions(archive,listing)
    linked = {row['address']:row for row in stats['functions']}
    native = size_ledger(archive,archived,count)
    modern = size_ledger(candidate,linked,stats['memory']['instructions'])
    native_named = {row['name']:row for row in archived.values()}
    modern_named = {row['name']:row for row in linked.values()}
    hotspots = {}
    for description, (old_name,new_name) in HOTSPOTS.items():
        old,new = native_named[old_name],modern_named[new_name]
        hotspots[description] = {
            'mparmBytes':old['bytes'], 'armPascalBytes':new['bytes'], 'delta':new['bytes']-old['bytes'],
            'mparmInstructions':old['instructionBytes'], 'armPascalInstructions':new['instructionBytes'],
        }
    result = {
        'archiveSha256':EXPECTED['bin'], 'archiveListingSha256':EXPECTED['lst'],
        'releaseSha256':build['sha256'], 'verifiedArchiveInstructions':mnemonics,
        'mparm':native, 'armPascal':modern, 'delta':{key:modern[key]-value for key,value in native.items()},
        'hotspots':hotspots, 'mainCycleCalls':main_cycle_counts(native_named['_MainCycle'],
            modern_named['UMAINCYCLE_$$_MAINCYCLE'],disassembly),
        'trig':{'mparm':own_call_closure(archived,('_sin','_cos')),
                'armPascal':own_call_closure(linked,('fpc_sin_real','fpc_cos_real'))},
    }
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'results.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(f'BIN {native["bin"]} -> {modern["bin"]}, {result["delta"]["bin"]:+} B')
    print(f'Instructions {native["instructions"]} -> {modern["instructions"]}, '
          f'{result["delta"]["instructions"]:+} B')
    print(f'Data and padding {native["dataAndPadding"]} -> {modern["dataAndPadding"]}, '
          f'{result["delta"]["dataAndPadding"]:+} B')
    print('MainCycle',result['mainCycleCalls'])
    print('Exclusive Sin/Cos spans',result['trig']['mparm']['exclusiveBytes'],
          '->',result['trig']['armPascal']['exclusiveBytes'])


if __name__ == '__main__':
    main()
