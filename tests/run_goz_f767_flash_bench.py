"""Validate and optionally bench-test the complete GOZ-Window W7 Flash image."""

import argparse
import ctypes
from datetime import datetime, timezone
import hashlib
import ipaddress
import json
from pathlib import Path
import re
import struct
import subprocess
import time

import apc
from compat.armbuild import validate_image
from compat.corpus import verify_snapshot
from compat.project import build_inputs
from compat.targets import get_target
from f401_flash_runner import CUBE, ROOT
from f401_ram_runner import tcl_path


TARGET = get_target('STM32F767ZI')
WORK = ROOT / 'build'
PROJECT = ROOT / 'legacy-snapshots/autonomy-20261206/GOZ-Window/GOZWindow.mppar'
DEFAULT_BACKUPS = WORK / 'bench-two-boards/20261209T064944Z'
BASELINE_MANIFEST = DEFAULT_BACKUPS / 'baselines.json'
DEFAULT_SERIAL = '0669FF555071494867074953'
ENDPOINT = ipaddress.IPv4Address('10.17.3.15')
EXPECTED_MAC = '0e-ad-0a-11-03-0f'
ID_ADDRESS = 0xE0042000
SIZE_ADDRESS = 0x1FF0F442
FAULT_WORDS = {'vtor':0xE000ED08,'cfsr':0xE000ED28,'hfsr':0xE000ED2C,
               'dfsr':0xE000ED30,'mmfar':0xE000ED34,'bfar':0xE000ED38,
               'rccCr':0x40023800,'rccPllCfgr':0x40023804,'rccCfgr':0x40023808,
               'rccAhb1Enr':0x40023830,'ethMacCr':0x40028000,'ethMacMiiAr':0x40028010,
               'ethMacA0hr':0x40028040,'ethMacA0lr':0x40028044,'ethDmaSr':0x40029014}


def utc():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def path_in_build(path):
    path = Path(path).resolve()
    if not path.is_relative_to(WORK) or path==WORK:
        raise ValueError(f'Expected a path below repository/build: {path}')
    return path


def path_sha(path):
    return sha(path.read_bytes())


def validate_artifact(artifact):
    metadata_path = artifact/'build-result.json'
    metadata_bytes = metadata_path.read_bytes()
    build = json.loads(metadata_bytes)
    if (build['status'],build['profile'],build['target']) != ('passed','release',TARGET.name):
        raise ValueError('Expected a successful STM32F767ZI Release build')
    if Path(build['elf']).stem.casefold() != 'gozwindow':
        raise ValueError('Expected the complete GOZWindow image')
    project = build['legacyProject']
    if project['excludedUnits'] or project.get('additionalSources'):
        raise ValueError('Expected the complete unmodified .mppar source list')
    manifest = verify_snapshot(PROJECT.parent)
    members = {file['path']:file['sha256'] for file in manifest['files']}
    recorded = Path(project['path']).resolve()
    if recorded != PROJECT and not recorded.is_relative_to(WORK):
        raise ValueError('The project must be the archived snapshot or a build copy')
    expected_sources, expected_flags, _, expected_meta = build_inputs(PROJECT)
    if (recorded.name.casefold() != PROJECT.name.casefold() or
            path_sha(recorded) != expected_meta['sha256'] or project['sha256'] != expected_meta['sha256'] or
            len(expected_sources) != 25 or len(project['sources']) != 25):
        raise ValueError('The .mppar checksum or its 25-source manifest differs from the snapshot')
    sources, defines, _, _ = build_inputs(recorded)
    if sources != [Path(source).resolve() for source in project['sources']]:
        raise ValueError('The source order differs from the .mppar')
    if set(build['preprocessing']['flags']).intersection({'w1','w2','w3','w4','w5','w6','w7','w8'}) != {'w7'}:
        raise ValueError('Expected exactly the W7 selector')
    if [Path(row['path']).resolve() for row in build['preprocessing']['definesFiles']] != defines:
        raise ValueError('The preprocessing files differ from the .mppar')
    verified = {'GOZWindow.mppar':expected_meta['sha256']}
    for copies, originals in ((sources,expected_sources),(defines,expected_flags)):
        if len(copies)!=len(originals):
            raise ValueError('The build copy is missing listed modules or directives')
        for copy,original in zip(copies,originals):
            key = original.relative_to(PROJECT.parent).as_posix()
            if not copy.is_relative_to(recorded.parent) or path_sha(copy)!=members[key]:
                raise ValueError(f'Archived source checksum mismatch: {key}')
            verified[key] = members[key]
    for row in build['preprocessing']['definesFiles']:
        if path_sha(Path(row['path'])) != row['sha256']:
            raise ValueError('A preprocessing file changed after the build')
    image = artifact/'GOZWindow.bin'
    data = image.read_bytes()
    if len(data)!=build['flashBytes'] or sha(data)!=build['sha256']:
        raise ValueError('BIN does not match the successful build checksum and length')
    symbols_file = artifact/'GOZWindow.symbols.txt'
    symbols_text = symbols_file.read_bytes()
    symbols = {parts[2]:int(parts[0],16) for line in symbols_text.decode('ascii').splitlines()
               if len(parts := line.split())==3}
    validate_image(TARGET,data,symbols)
    vectors = struct.unpack_from(f'<{TARGET.vector_bytes // 4}I',data)
    for raw in build['interruptBindings']:
        slot = raw['vectorIndex']
        if not 1<=slot<len(vectors) or vectors[slot] != (symbols[f'APC_ENTRY_{slot}'] | 1):
            raise ValueError(f'Missing exception vector {slot} from the build metadata')
    return image,data,{'flashBytes':len(data),'sha256':sha(data),'buildMetadataSha256':sha(metadata_bytes),
                       'symbolsSha256':sha(symbols_text),'sourceSha256':verified,
                       'initialSp':vectors[0],'reset':vectors[1],'interruptCount':len(build['interruptBindings'])}


def validate_backups(backups, serial):
    first,second = backups
    manifest = json.loads(BASELINE_MANIFEST.read_bytes())['f767']
    if first==second or {first.name,second.name}!={'f767-before-1.bin','f767-before-2.bin'}:
        raise ValueError('Expected two distinct full F767 backup files')
    expected = first.read_bytes()
    if len(expected)!=TARGET.flash_bytes or expected!=second.read_bytes():
        raise ValueError('Both full F767 backup reads must match')
    if (manifest['serial'],manifest['sha256'],manifest['size']) != (serial,sha(expected),len(expected)):
        raise ValueError('Complete backup checksum or probe does not match baselines.json')
    return expected


def invoke(folder, label, argv, *, timeout=20, check=True):
    proc = subprocess.run(list(map(str,argv)),capture_output=True,timeout=timeout)
    text = (proc.stdout+proc.stderr).decode('utf-8',errors='replace')
    (folder/f'{label}.log').write_text(text,encoding='utf-8')
    if check and proc.returncode:
        raise RuntimeError(f'{label} exit {proc.returncode}: {text[-1200:]}')
    return proc.returncode,text


class Programmer:
    def __init__(self, folder, serial):
        self.folder = folder
        self.serial = serial

    def call(self, label, *args):
        command = [CUBE,'-c','port=SWD',f'sn={self.serial}','mode=HOTPLUG','freq=1000',*args]
        _,text = invoke(self.folder,label,command,timeout=240)
        if re.search(r'\bError\s*:',text,re.I):
            raise RuntimeError(f'{label}: {text[-1800:]}')
        identity = re.search(r'ST-LINK SN\s*:\s*([0-9A-Fa-f]{24})',text,re.I)
        if not identity or identity[1].upper()!=self.serial:
            raise RuntimeError(f'{label}: wrong ST-Link in CubeProgrammer output')
        return text

    def identify(self, label='identity'):
        text = self.call(label,'-r32',hex(ID_ADDRESS),4,'-r16',hex(SIZE_ADDRESS),2)
        raw = memory_word(text,ID_ADDRESS,8)
        size = memory_word(text,SIZE_ADDRESS,4)
        if raw & 0xFFF != 0x451 or size!=2048:
            raise RuntimeError(f'Wrong raw F767 device or flash size: {raw:#010x}, {size} KiB')
        return {'rawId':raw,'flashKiB':size}

    def read_pair(self, label, data, *, halt=False):
        reads = []
        for index in (1,2):
            part = f'{label}-{index}'
            image = self.folder/f'{part}.bin'
            self.call(part,*(['-halt'] if halt else []),'-u',hex(TARGET.flash_base),len(data),image)
            observed = image.read_bytes()
            reads.append({'bytes':len(observed),'sha256':sha(observed),'file':image.name})
            if observed!=data:
                raise RuntimeError(f'{part}: Flash bytes differ from the expected image; see {image.name}')
        return reads

    def openocd(self, label, commands, *, work_area=0):
        if not re.fullmatch(r'[0-9A-F]{24}',self.serial):
            raise RuntimeError('OpenOCD requires the selected ST-Link serial')
        config = self.folder/f'{label}.cfg'
        config.write_text('\n'.join([
            'gdb_port disabled','tcl_port disabled','telnet_port disabled',
            f'set WORKAREASIZE {work_area:#x}','source [find interface/stlink-dap.cfg]',
            'transport select dapdirect_swd',f'adapter serial {self.serial}',
            'source [find target/stm32f7x.cfg]','adapter speed 1000',
            'reset_config none','cortex_m reset_config sysresetreq','init','halt',
            f'if {{([mrw {ID_ADDRESS:#x}] & 0xFFF) != 0x451 || [mrh {SIZE_ADDRESS:#x}] != 2048}} '
            '{error "Wrong F767 device or Flash size"}',
            *commands,'shutdown','',
        ]),encoding='ascii')
        tools = apc.backend().tools({'root':ROOT},debug=True)
        _,text = invoke(self.folder,label,[tools['openocd'],'-s',tools['openocdScripts'],'-f',config],timeout=300)
        if re.search(r'^Error\s*:',text,re.M | re.I):
            raise RuntimeError(f'{label}: {text[-1800:]}')
        return text

    def reset(self, label):
        self.openocd(label,['reset run'])
        return utc()

    def program(self, label, image, data):
        if image.read_bytes()!=data:
            raise RuntimeError('The reviewed programming image changed')
        self.identify(label+'-identity')
        image_arg = f'{tcl_path(image)} {TARGET.flash_base:#010x} bin'
        self.openocd(label,['reset halt',f'flash write_image erase {image_arg}',f'verify_image {image_arg}'],
                     work_area=0x2000)
        return self.read_pair(label+'-readback',data,halt=True)

    def hardware_mac(self, label):
        high, low = FAULT_WORDS['ethMacA0hr'], FAULT_WORDS['ethMacA0lr']
        output = self.call(label,'-r32',hex(high),4,'-r32',hex(low),4)
        data = (memory_word(output,low,8).to_bytes(4,'little')
                + (memory_word(output,high,8) & 0xFFFF).to_bytes(2,'little'))
        return data.hex('-')

    def diagnostics(self, halt):
        args = [item for address in FAULT_WORDS.values() for item in ('-r32',hex(address),4)]
        if halt:
            args = ['-halt','-coreReg','PC','MSP','XPSR',*args]
        text = self.call('candidate-diagnostics',*args)
        return {name:memory_word(text,address,8) for name,address in FAULT_WORDS.items()}


def memory_word(text, address, digits):
    match = re.search(rf'0x{address:X}\s*:\s*([0-9A-Fa-f]{{{digits}}})\b',text,re.I)
    if not match:
        raise RuntimeError(f'Missing raw value at {address:#010x}')
    return int(match[1],16)


def powershell_json(folder, label, command):
    prefix = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; $ErrorActionPreference='Stop'; "
    _,text = invoke(folder,label,['powershell.exe','-NoProfile','-NonInteractive','-Command',prefix+command])
    return json.loads(text)


def find_interface(folder, requested_index):
    rows = powershell_json(folder,'host-ipv4',"ConvertTo-Json -InputObject @(Get-NetIPAddress -AddressFamily IPv4 "
                           "-AddressState Preferred | Select-Object IPAddress,PrefixLength,InterfaceIndex,InterfaceAlias) -Compress")
    candidates = []
    for row in rows:
        address = ipaddress.IPv4Interface(f"{row['IPAddress']}/{row['PrefixLength']}")
        if (ENDPOINT in address.network and address.ip!=ENDPOINT and
                (requested_index is None or requested_index==row['InterfaceIndex'])):
            candidates.append(row)
    if len(candidates)!=1:
        raise RuntimeError(f'Expected exactly one usable interface on the {ENDPOINT} subnet; found {candidates}')
    return candidates[0]


def neighbors(folder, label, interface, endpoint=ENDPOINT):
    index = int(interface['InterfaceIndex'])
    return powershell_json(folder,label,
        f"ConvertTo-Json -InputObject @(Get-NetNeighbor -AddressFamily IPv4 -InterfaceIndex {index} | "
        f"Where-Object IPAddress -eq '{endpoint}' | Select-Object IPAddress,LinkLayerAddress,State) -Compress")


def normalize_mac(mac):
    return ':'.join(re.findall(r'[0-9a-f]{2}',mac.lower()))


class IPv4Ping:
    def __init__(self, endpoint=ENDPOINT, payload=b'ARM Pascal GOZ-Window bench'):
        self.endpoint=ipaddress.IPv4Address(endpoint)
        self.payload=payload
        dll = ctypes.WinDLL('iphlpapi.dll',use_last_error=True)
        pointer, u32, u16 = ctypes.c_void_p,ctypes.c_uint32,ctypes.c_uint16
        self.create = dll.IcmpCreateFile
        self.create.restype = pointer
        self.create.argtypes = []
        self.close = dll.IcmpCloseHandle
        self.close.argtypes = [pointer]
        self.close.restype = ctypes.c_int
        self.send = dll.IcmpSendEcho2Ex
        self.send.argtypes = [pointer,pointer,pointer,pointer,u32,u32,pointer,u16,pointer,pointer,u32,u32]
        self.send.restype = u32

    def __call__(self, local, timeout_ms=1000):
        handle = self.create()
        if handle in (None,ctypes.c_void_p(-1).value):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            payload = ctypes.create_string_buffer(self.payload)
            reply = ctypes.create_string_buffer(512)
            src = int.from_bytes(ipaddress.IPv4Address(local).packed,'little')
            dst = int.from_bytes(self.endpoint.packed,'little')
            sent = utc()
            replies = self.send(handle,None,None,None,src,dst,payload,len(payload)-1,None,reply,len(reply),timeout_ms)
            error = ctypes.get_last_error() if not replies else None
            record = {'sentUtc':sent,'receivedUtc':utc(),'localIPv4':local,'replyCount':replies,'win32Error':error}
            if replies:
                address,status,rtt = struct.unpack_from('<III',reply)
                record.update(replyIPv4=str(ipaddress.IPv4Address(address.to_bytes(4,'little'))),icmpStatus=status,rttMs=rtt)
            return record
        finally:
            self.close(handle)


def matching_dynamic_neighbor(rows, expected_mac=EXPECTED_MAC):
    if len(rows) != 1:
        return False
    state = rows[0]['State']
    dynamic = state in (2,3,4,5) or str(state).casefold() in ('probe','delay','stale','reachable')
    return dynamic and normalize_mac(rows[0]['LinkLayerAddress'] or '') == normalize_mac(expected_mac)


def observe_network(folder, label, interface, ping, samples, verify_mac=None, *,
                    endpoint=ENDPOINT, expected_mac=EXPECTED_MAC):
    before = neighbors(folder,label+'-neighbors-initial',interface,endpoint)
    local = interface['IPAddress']
    result = {'neighborsInitial':before,'targetIPv4':str(endpoint),'expectedMac':expected_mac,'pings':[]}
    if before and any(str(row['State']).casefold()=='permanent' or row['State']==6 for row in before):
        result.update(status='failed',error='The endpoint has a permanent ARP entry; cache left untouched')
        return result
    if before:
        status,_ = invoke(folder,label+'-arp-delete',['arp.exe','-d',str(endpoint),local],check=False)
        result['arpDeleteExit'] = status
    result['neighborsBeforePing'] = neighbors(folder,label+'-neighbors-after-delete',interface,endpoint)
    result['arpCheckedUtc'] = utc()
    pending = result['neighborsBeforePing']
    result['arpRecreatedObserved'] = False
    result['arpUnresolvedBeforePing'] = (len(pending) == 1 and pending[0]['State'] in (0,1,'Unreachable','Incomplete')
                                         and normalize_mac(pending[0]['LinkLayerAddress'] or '') in ('','00:00:00:00:00:00'))
    if pending and not result['arpUnresolvedBeforePing']:
        if result.get('arpDeleteExit') != 0 or not matching_dynamic_neighbor(pending,expected_mac) or verify_mac is None:
            result.update(status='failed',error='Could not establish scoped ARP evidence on the selected interface')
            return result
        result['hardwareMac'] = verify_mac(label+'-hardware-mac')
        if normalize_mac(result['hardwareMac']) != normalize_mac(expected_mac):
            result.update(status='failed',error='The live MAC register does not match the dynamic ARP entry')
            return result
    for _ in range(samples):
        result['pings'].append(ping(local))
        time.sleep(0.25)
    result['neighborsAfterPing'] = neighbors(folder,label+'-neighbors-final',interface,endpoint)
    fresh_match = matching_dynamic_neighbor(result['neighborsAfterPing'],expected_mac)
    result['arpRecreatedObserved'] = not pending and fresh_match
    successes = sum(row.get('replyIPv4')==str(endpoint) and row.get('icmpStatus')==0 for row in result['pings'])
    result['matchingIcmpReplies'] = successes
    result['status'] = 'passed' if fresh_match and successes==samples else 'failed'
    return result


def record_report(folder, report):
    scratch = folder/'result.json.tmp'
    scratch.write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    scratch.replace(folder/'result.json')


def run(folder, serial, data, backup_data, report, *, interface_index, keep_failed, hold, restore_only, settling, live_data=None):
    programmer = Programmer(folder,serial)
    stage_image = folder/'candidate.bin'
    restore_image = folder/'rollback.bin'
    touched = False
    try:
        ping = IPv4Ping()
        stage_image.write_bytes(data)
        restore_image.write_bytes(backup_data)
        report['identity'] = programmer.identify()
        if not restore_only:
            interface = find_interface(folder,interface_index)
            report['interface'] = interface
            report['baselineNetwork'] = observe_network(folder,'baseline',interface,ping,3,programmer.hardware_mac)
            if report['baselineNetwork']['status']!='passed':
                raise RuntimeError('Baseline did not establish the W7 MAC and three fresh ICMP replies')
            live_prefix = backup_data[:len(data)] if live_data is None else live_data
            report['baselineLivePrefix'] = programmer.read_pair('baseline-live-prefix',live_prefix)
        label, payload, expected = ('restore-archive',restore_image,backup_data) if restore_only else ('program-candidate',stage_image,data)
        report['writeAttempted'] = True
        record_report(folder,report)
        touched = True
        report['verifiedReadback'] = programmer.program(label,payload,expected)
        report['resetUtc'] = programmer.reset(label+'-reset')
        time.sleep(settling)
        if restore_only:
            interface = find_interface(folder,interface_index)
            report['interface'] = interface
        report['runtimeNetwork'] = observe_network(folder,'runtime',interface,ping,3,programmer.hardware_mac)
        if report['runtimeNetwork']['status']!='passed':
            raise RuntimeError('Runtime did not establish the W7 MAC and three fresh ICMP replies')
        report['status'] = 'restored' if restore_only else 'passed'
    except BaseException as error:
        report.update(status='failed',error=str(error)[-2000:])
        if touched:
            try:
                report['diagnostics'] = programmer.diagnostics(hold if keep_failed else not restore_only)
            except Exception as diagnostic_error:
                report['diagnosticError'] = str(diagnostic_error)[-2000:]
        if touched and not restore_only and not keep_failed:
            try:
                report['restoreReadback'] = programmer.program('restore-after-failure',restore_image,backup_data)
                report['restoreResetUtc'] = programmer.reset('restore-after-failure-reset')
                time.sleep(settling)
                report['restoredNetwork'] = observe_network(folder,'restored',interface,ping,3,programmer.hardware_mac)
                if report['restoredNetwork']['status']!='passed':
                    raise RuntimeError('Full Flash was restored and verified; baseline Ethernet did not recover')
            except Exception as recovery_error:
                report['recoveryError'] = str(recovery_error)[-2000:]
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--probe',required=True)
    parser.add_argument('--artifact',type=Path,required=True)
    parser.add_argument('--snapshots',nargs=2,type=Path,
                        default=[DEFAULT_BACKUPS/f'f767-before-{n}.bin' for n in (1,2)])
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--live-artifact',type=Path,
                        help='Verify an already installed ARM Pascal Release before replacing it')
    parser.add_argument('--interface-index',type=int)
    parser.add_argument('--settle',type=float,default=5)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--execute',action='store_true',help='Program and test the candidate')
    mode.add_argument('--restore-only',action='store_true',help='Restore and verify the full archived firmware')
    parser.add_argument('--keep-failed',action='store_true',help='Keep an unsuccessfully tested candidate in Flash')
    parser.add_argument('--hold',action='store_true',help='Halt the failed candidate while collecting core diagnostics')
    args = parser.parse_args()
    serial = args.probe.upper()
    if not re.fullmatch(r'[0-9A-F]{24}',serial) or not 0<=args.settle<=120:
        parser.error('Use a 24-digit hexadecimal ST-Link serial and a settle time from 0 to 120 seconds')
    if (args.hold and not args.keep_failed) or (args.keep_failed and not args.execute):
        parser.error('--hold requires --keep-failed, and --keep-failed requires --execute')
    artifact,folder = map(path_in_build,(args.artifact,args.output))
    backups = [path_in_build(path) for path in args.snapshots]
    image,data,checksum_manifest = validate_artifact(artifact)
    baseline = validate_backups(backups,serial)
    live_data = None
    if args.live_artifact:
        _,live_data,_ = validate_artifact(path_in_build(args.live_artifact))
    folder.mkdir(parents=True,exist_ok=False)
    report = {'status':'offline-validated','target':TARGET.name,'probeSerial':serial,'image':str(image),
              'candidate':checksum_manifest,'backups':[str(p) for p in backups],'backupSha256':sha(baseline),
              'backupBytes':len(baseline),'writeAttempted':False,'createdUtc':utc(),'programmer':'OpenOCD','independentReadback':'STM32CubeProgrammer'}
    if live_data is not None:
        report['expectedLiveImageSha256'] = sha(live_data)
    try:
        if args.execute or args.restore_only:
            report.update(status='started',keepFailed=args.keep_failed,hold=args.hold,restoreOnly=args.restore_only)
            record_report(folder,report)
            run(folder,serial,data,baseline,report,interface_index=args.interface_index,
                keep_failed=args.keep_failed,hold=args.hold,restore_only=args.restore_only,settling=args.settle,live_data=live_data)
    finally:
        record_report(folder,report)
        print(json.dumps({key:report[key] for key in ('status','target','probeSerial','writeAttempted')},indent=2))
        print(folder/'result.json')


if __name__=='__main__':
    main()
