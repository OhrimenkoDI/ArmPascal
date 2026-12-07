"""Compile an entire immutable H743 descriptor-only unit; read data, never run USB."""
import json
import apc
import compare_targets as native
from compat.targets import TARGETS
from compat.corpus import verify_snapshot
from run_record_constants import validate
from run_record_layout import observe
from run_record_strings import native_values
from run_nvic import write,sha
from emulator_version import engine_info

ROOT=apc.ROOT;WORK=ROOT/'build/legacy-usb-descriptor-tests';MARKER=0x600D008B
SNAPSHOT=ROOT/'legacy-snapshots/autonomy-20261206/RFGrountH743'
UNIT=SNAPSHOT/'USB/uUSBDescCDC.mpas'
UNIT_SHA='429f0fcdb17f100e4cb69ca0ea2a04197f643a78d2d5207e83ebac9c7aaf7df1'

def prepare():
    verify_snapshot(SNAPSHOT);assert sha(UNIT)==UNIT_SHA
    spec={'USBDeviceDesc':bytes.fromhex('12 01 00 02 02 00 00 40 BC 2D 03 04 00 01 01 02 03 01'),
        'USBConfigDesc':bytes.fromhex('09 02 43 00 02 01 00 80 32 09 04 00 00 01 02 02 01 00 05 24 00 10 01 05 24 01 00 01 04 24 02 02 05 24 06 00 01 07 05 82 03 08 00 10 09 04 01 00 02 0A 00 00 00 07 05 01 02 40 00 00 07 05 81 02 40 00 00'),
        'USBStrLangID':bytes.fromhex('04 03 09 04')}
    for name,value in [('USBStrManufacturer','Okhrimenko'),('USBStrProduct','RFGrountH743 VCP'),('USBStrSerial','H743-CDC-00001')]:
        raw=value.encode('utf-16le');spec[name]=bytes([len(raw)+2,3])+raw
    expected=[];body=['OutputIndex:=0;']
    for name,raw in spec.items():
        expected += [len(raw),*raw]
        body += [f'Results[OutputIndex]:=SizeOf({name});Inc(OutputIndex);Ptr:=@{name};',
            f'for I:=0 to {len(raw)-1} do begin Results[OutputIndex]:=Ptr^;Inc(Ptr);Inc(OutputIndex);end;']
    body += [f'Results[OutputIndex]:=dword(@{name});Inc(OutputIndex);' for name in spec]
    count=len(expected)+len(spec)
    source=write(WORK/'input/LegacyUSBData.mpas',f'program LegacyUSBData;uses uUSBDescCDC;var Results:array[0..{count}]of dword;Ptr:^byte;I,OutputIndex:word;begin\n'+'\n'.join(body)+f'\nResults[{count}]:=${MARKER:X};while true do;end.')
    return source,spec,expected,count

def main():
    tracked=['tests/run_legacy_usb_descriptors.py','compat/byte_constants.py','compat/record_constants.py','compat/frontend.py','compat/arrays.py','compat/strings.py','compat/records.py','compat/ascii.py','compat/capacities.py','compat/armbuild.py','apc.py','tests/run_record_constants.py','tests/run_record_layout.py','tests/run_record_strings.py']
    report={'status':'running','hardwareTested':False,'scope':'Full unchanged uUSBDescCDC from RFGrountH743; its six arrays read in a separate wrapper on all six targets. No USB runtime, peripheral, protocol or full application claim.',
        'legacyUnit':UNIT.relative_to(ROOT).as_posix(),'legacyUnitSha256':UNIT_SHA,'sourceHashes':{p:sha(ROOT/p) for p in tracked},
        'fpcSha256':sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),'emulator':engine_info(),'targets':{}}
    try:
        source,spec,expected,count=prepare();report['wrapperSha256']=sha(source);report['specification']={n:b.hex() for n,b in spec.items()}
        for target in TARGETS.values():
            # Short data-only probes may finish before Windows releases the
            # copied executable. Do not overwrite another target's compiler.
            native.WORK=WORK/'native'/target.name
            compiler=native.prepare_native(target);row={};report['targets'][target.name]=row
            out,built=native.build_native(compiler,target,source,[UNIT])
            values=native_values(out,built,target,compiler,source.stem,count,MARKER)
            checked=validate(out,source,native.machine(target,compiler)['flashBase'],values,spec,expected)
            row['native']={'binSha256':built['sha256'],'inputHashes':built['inputHashes'],'flashBytes':built['flashBinBytes'],'staticRamBytes':built['staticRamBytes'],**checked}
            for profile in ('debug','release'):
                out=WORK/target.name/profile;built=apc.build(source,[UNIT],out,profile,target=target.name)
                values,stats=observe(out,source.stem,count,MARKER,target)
                checked=validate(out,source,target.flash_base,values,spec,expected)
                row[profile]={'binSha256':built['sha256'],'flashBytes':built['flashBytes'],'staticRamBytes':built['staticRamBytes'],'execution':stats,**checked}
            print(target.name,'whole legacy descriptor unit:',len(expected),'values and six Flash arrays match',flush=True)
        verify_snapshot(SNAPSHOT)
        builds=[b for target in report['targets'].values() for b in target.values()]
        report['summary']={'images':len(builds),'nativeImages':6,'armPascalImages':12,'checkedValues':sum(b['checkedValues'] for b in builds)}
        report['status']='passed'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/'reports/legacy-usb-descriptor-tests.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())

if __name__=='__main__':main()
