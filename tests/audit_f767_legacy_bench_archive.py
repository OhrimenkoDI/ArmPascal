"""Stage pinned F767 mPARM archives for offline checks. Does not access hardware or network."""
import ipaddress
import json
from pathlib import Path
import re
import struct
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import apc
from compat.corpus import sha, verify_snapshot
from compat.preprocessor import flags_from_pld
from compat.project import build_inputs, read_source
from compat.targets import get_target


ROOT = apc.ROOT
SNAPSHOTS = ROOT/'legacy-snapshots/autonomy-20261206'
LISTINGS = ROOT/'legacy-snapshots/listings-20261207'
WORK = ROOT/'build/f767-legacy-bench-preflight'
TARGET = get_target('STM32F767ZI')
ARCHIVES = {
    'GOZ-Shuttle': {
        'name':'G3D', 'bytes':110512, 'reset':0x080197B9,
        'bin':'892bee46ebefcdc37e0b9039ca17f937f0ee145a0c514b94d808d81535b36afd',
        'hex':'96bd9b992e8029592ff0aaeb9753ffbddbfb04390485a2d11ad460c3104bf373',
        'lst':'f348792668873c36c0fb8c563ed520692d968c4fc2a73ec1c070aefb57b811e6',
    },
    'GOZ-G2T': {
        'name':'G2T', 'bytes':106192, 'reset':0x08018629,
        'bin':'5d61a34a2e54a3f4a3bf61de1a880bbb2a19f51f90dbd3550caefc15fec629ac',
        'hex':'4a7c0447745ac734dd44341e787939ee64f9e280457740978912caabdda6f468',
        'lst':'9cebe94e59c60c73b8033037ae415f4adb9d91f30dd24c7f29d828693bed2031',
    },
}
IP_FIELDS = re.compile(r'\bcEth_Config_(IP|GateWay|DNS|Mask)\s*:\s*TIP_Addr\s*=\s*\(([\d,\s]+)\)', re.I)
SEC = re.compile(r'^\s*\d+\s+\.sec\d+\s+([0-9a-f]+)\s+([0-9a-f]+)\s+([0-9a-f]+)\s+',re.M)


def network(snapshot,data):
    source = snapshot/'Ethernet/Drv_Ethernet.mpas'
    driver,_ = read_source(source)
    keys = ('ip','gateway','dns','mask')
    addresses = {}
    for key in keys:
        values = {ipaddress.IPv4Address(bytes(map(int,fields.split(','))))
                  for field,fields in IP_FIELDS.findall(driver) if field.casefold()==key}
        address, = values
        addresses[key] = str(address)
    assert re.search(r'cEth_Config_MAC\s*:.*?=\s*\(\$DE[^\r\n]*[\r\n]+\s*\$AD\s*,'
                     r'\s*cEth_Config_IP\[0\]\s*,\s*cEth_Config_IP\[1\]\s*,'
                     r'\s*cEth_Config_IP\[2\]\s*,\s*cEth_Config_IP\[3\]',driver)
    mac = b'\xde\xad'+ipaddress.IPv4Address(addresses['ip']).packed
    assert data.count(mac)==1
    return {**addresses,'mac':mac.hex('-'),'archiveMacAddress':f'0x{TARGET.flash_base+data.index(mac):08X}',
            'driverSha256':sha(source),'icmpPayloadBytes':32}


def verify_archive(project,expected,gnu,backend):
    snapshot = SNAPSHOTS/project
    manifest = verify_snapshot(snapshot)
    original = Path(manifest['original'])
    stem = expected['name']
    listing = LISTINGS/project/f'{stem}.lst'
    assert sha(listing)==expected['lst']
    out = WORK/project
    out.mkdir(parents=True,exist_ok=True)
    file_info = {}
    for extension in ('bin','hex','lst'):
        source = original/f'{stem}.{extension}'
        assert sha(source)==expected[extension],source
        file_info[extension] = {'source':str(source),'bytes':source.stat().st_size,'sha256':expected[extension]}
        if extension in ('bin','hex'):
            copy = out/source.name
            copy.write_bytes(source.read_bytes())
            assert sha(copy)==expected[extension]
            file_info[extension]['staged']=str(copy)

    def convert(tool,*args):
        return backend.checked([gnu/f'arm-none-eabi-{tool}.exe',*args],out)

    hex_name = f'{stem}.hex'
    records = SEC.findall(convert('objdump','-b','ihex','-h',hex_name))
    assert records and all(vma==lma for _,vma,lma in records)
    sections = sorted((int(vma,16),int(size,16)) for size,vma,_ in records)
    end = TARGET.flash_base
    for start,size in sections:
        assert start==end and size>0
        end += size
    convert('objcopy','-I','ihex','-O','binary',hex_name,'from-hex.bin')
    data = (out/f'{stem}.bin').read_bytes()
    assert data==(out/'from-hex.bin').read_bytes()
    assert len(data)==expected['bytes']==end-TARGET.flash_base
    stack,reset = struct.unpack_from('<II',data)
    assert stack==0x2007FFFC and reset==expected['reset']
    assert reset&1 and TARGET.flash_base<=(reset&~1)<end
    entry = snapshot/f'{stem}.mppar'
    sources,flags,_,project_meta = build_inputs(entry)
    assert project_meta['device']==TARGET.name and project_meta['clockHz']==216_000_000
    live_sources,live_flags,_,live_project = build_inputs(original/entry.name)
    assert live_project['device']==TARGET.name and live_project['clockHz']==216_000_000
    for files,originals in ((sources,live_sources),(flags,live_flags)):
        assert [(path.name.casefold(),sha(path)) for path in files] == [
            (path.name.casefold(),sha(path)) for path in originals]
    selection = sorted(set().union(*(flags_from_pld(read_source(path)[0],str(path)) for path in flags)))
    assert manifest==verify_snapshot(snapshot)
    for details in file_info.values():
        assert sha(details['source'])==details['sha256']
    return {'archivedArtifacts':file_info,'projectSha256':project_meta['sha256'],
            'originalProjectSha256':live_project['sha256'],'sources':len(sources),
            'flags':selection,'flashFirst':f'0x{TARGET.flash_base:08X}','flashEndExclusive':f'0x{end:08X}',
            'initialSp':f'0x{stack:08X}','resetVector':f'0x{reset:08X}',
            'network':network(snapshot,data)}


def main():
    backend = apc.backend()
    gnu = Path(backend.tools({'root':ROOT})['armGnuBin'])
    result = {name:verify_archive(name,metadata,gnu,backend) for name,metadata in ARCHIVES.items()}
    (WORK/'archives.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    for name,row in result.items():
        print(name,row['archivedArtifacts']['bin']['bytes'],'bytes BIN,',row['network']['ip'],
              row['network']['mac'],row['sources'],'project sources')


if __name__=='__main__':
    main()
