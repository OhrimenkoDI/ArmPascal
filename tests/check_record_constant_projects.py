"""Reproducible full-project and full-USB-unit build attempts; never execute USB."""
import json
import apc
import check_systick_projects
from compat.corpus import verify_snapshot
from run_nvic import write,sha

ROOT=apc.ROOT
def main():
    check_systick_projects.main()
    original=ROOT/'legacy-snapshots/autonomy-20261206/ServoEEPROM/USBdsc.mpas'
    verify_snapshot(original.parent)
    assert sha(original)=='7ce50223a5982d55b822b3e166b2397865ec8e390c43051a0e85067a2c6cb8bd'
    source=write(ROOT/'build/record-constant-tests/full-unit/USBDescriptorProbe.mpas','program USBDescriptorProbe;uses USBdsc;begin USB_Init_desc;while true do;end.')
    report={'hardwareTested':False,'sourceSha256':sha(original),'scope':'Full immutable USBdsc with a build-only wrapper; no USB or hardware execution.'}
    try:
        report['build']=apc.build(source,[original],ROOT/'build/record-constant-tests/full-unit/release','release',target='STM32F401CC')
        report['status']='built only'
    except (ValueError,RuntimeError) as exc:
        report.update(status='rejected',diagnostic=str(exc),exception=type(exc).__name__)
        print('Full USBdsc:',type(exc).__name__,str(exc)[:4000],flush=True)
    verify_snapshot(original.parent)
    report['sourceHashes']={p:sha(ROOT/p) for p in ['tests/check_record_constant_projects.py','compat/record_constants.py','compat/records.py','compat/strings.py','compat/frontend.py','apc.py']}
    (ROOT/'reports/record-constant-full-usb-attempt.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())

if __name__=='__main__':main()
