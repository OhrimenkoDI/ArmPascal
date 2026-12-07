"""Sequential revalidation after the IRQ frontend/backend change; no original projects."""
import argparse,hashlib,json,subprocess,sys
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
BASE='5c4b876'
JOBS=[
 ('variant-string-tests.json','run_variant_strings.py',()),
 ('usb-queue-tests.json','run_usb_queue.py',()),
 ('callback-unit-tests.json','run_callback_units.py',()),
 ('string-import-tests.json','run_string_imports.py',()),
 ('char-call-tests.json','run_char_calls.py',()),
 ('byte-constant-tests.json','run_byte_constants.py',()),
 ('signed-hex-tests.json','run_signed_hex.py',()),
 ('scoped-alias-tests.json','run_scoped_aliases.py',()),
 ('record-member-tests.json','run_record_members.py',()),
 ('float-format-tests.json','run_float_format.py',()),
 ('soft-rounding-control.json','run_soft_rounding_control.py',()),
 ('bit-investigation.json','investigate_bits.py',()),
 ('gpio-layer-tests.json','run_gpio.py',()),
 ('gpio-library-tests.json','run_gpio_library.py',()),
 ('sbit-binding-tests.json','run_sbit_bindings.py',()),
 ('sbit-expression-tests.json','run_sbits.py',()),
 ('sbit-shift-tests.json','run_sbit_shift.py',()),
 ('ram-bit-tests.json','run_ram_bits.py',()),
 ('bit-condition-tests.json','run_bit_conditions.py',()),
 ('gpioc-tests.json','run_gpioc.py',()),
 ('ram-scope-investigation.json','investigate_ram_scopes.py',()),
 ('ram-scope-tests.json','run_ram_scopes.py',()),
 ('save-chanel-tests.json','run_save_chanel.py',()),
 ('runtime-library-tests.json','run_runtime_libraries.py',()),
 ('f401-isr-investigation.json','investigate_f401_isr.py',()),
 ('interrupt-tests.json','run_interrupts.py',()),
]
HARDWARE=[
 ('hardware-f401-flash-tests.json','run_hardware_f401_flash.py',('--execute',)),
 ('hardware-f401-flash-bringup.json','run_hardware_f401_flash.py',('--quick','--execute')),
 ('hardware-f401-ram-bringup.json','run_hardware_f401_ram.py',('--quick','--execute')),
 ('hardware-f401-irq-tests.json','run_hardware_f401_irq.py',('--execute',)),
 ('hardware-f401-interrupt-tests.json','run_hardware_f401_interrupts.py',('--execute',)),
]


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def accepted(name,data):
    return data['status'].startswith('passed') or (name=='ram-scope-investigation.json' and data['status']=='completed investigation')


REPORT_INPUTS={'sbit-binding-tests.json':{
    'baselineSha256':'reports/bit-investigation.json',
    'corpusMatrixSha256':'reports/corpus-matrix.json',
    'includeDependenciesSha256':'reports/include-dependencies.json'}}


def declared_hashes(data,name=None):
    result=dict(data.get('sourceHashes',{}))
    result.update({'compat/'+name:digest for name,digest in data.get('adapterHashes',{}).items()})
    result.update({path:data[field] for field,path in REPORT_INPUTS.get(name,{}).items()})
    assert result,'Report has no declared source fingerprints'
    return result


def canonical_report(path,translations):
    """Git stores JSON with LF. Rewrite only fingerprints of normalized inputs."""
    raw=path.read_bytes();before=hashlib.sha256(raw).hexdigest();data=json.loads(raw)
    changed=0
    def update(value):
        nonlocal changed
        if isinstance(value,dict):return {k:update(v) for k,v in value.items()}
        if isinstance(value,list):return [update(v) for v in value]
        if isinstance(value,str) and value in translations:
            changed+=1;return translations[value]
        return value
    after_data=update(data)
    normalized=((json.dumps(after_data,indent=2,ensure_ascii=False)+'\n').encode('utf-8') if changed else raw.replace(b'\r\n',b'\n'))
    assert json.loads(normalized)==after_data
    path.write_bytes(normalized);after=sha(path)
    if before!=after:translations[before]=after
    return after_data,{'report':path.name,'beforeSha256':before,'afterSha256':after,'fingerprintsUpdated':changed}


def hashes(value,path=''):
    result={}
    if isinstance(value,dict):
        for key,item in value.items():
            if key in ('binSha256','imageSha256') or key=='sha256' and ('flashBytes' in value or 'flashBinBytes' in value):
                result[path+'/'+key]=item
            else:result.update(hashes(item,path+'/'+key))
    elif isinstance(value,list):
        for i,item in enumerate(value):result.update(hashes(item,path+'/'+str(i)))
    return result


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--hardware',action='store_true')
    parser.add_argument('--force',action='store_true',help='Rebuild all selected jobs, including newly added frontend dependencies absent from older reports')
    args=parser.parse_args()
    logs=ROOT/'build/interrupt-tests/regression-logs';logs.mkdir(parents=True,exist_ok=True)
    report={'status':'running','createdUtc':datetime.now(timezone.utc).isoformat(),'baselineCommit':BASE,
        'scope':'Rerun only reports whose declared source hashes changed; compare image hashes with the pre-ISR commit. Hardware jobs require explicit --hardware.',
        'hardwareRequested':args.hardware,'forcedRebuild':args.force,'jobs':[]}
    output=ROOT/'reports/interrupt-regressions.json'
    previous={}
    translations={};normalizations=[]
    if output.exists():
        old=json.loads(output.read_text(encoding='utf-8'))
        if old.get('baselineCommit')==BASE and old.get('hardwareRequested')==args.hardware:
            previous={r['report']:r for r in old.get('jobs',[])}
            report['createdUtc']=old['createdUtc']
            report['resumedUtc']=datetime.now(timezone.utc).isoformat()
            normalizations=old.get('normalizations',[])
            for item in normalizations:
                p=ROOT/'reports'/item['report']
                if p.exists() and sha(p)==item['afterSha256']:
                    translations[item['beforeSha256']]=item['afterSha256']
    report['sourceHashes']={'tests/refresh_interrupt_regressions.py':sha(Path(__file__))}
    report['normalizations']=normalizations
    try:
        # The binding report records the corpus checksum; normalize that input
        # first so its unchanged data survives Git's LF checkout policy.
        for name in ('corpus-matrix.json','owned-library-project-attempts.json'):
            _,normalized=canonical_report(ROOT/'reports'/name,translations)
            if normalized['beforeSha256']!=normalized['afterSha256']:normalizations.append(normalized)
        for name,script,extra in JOBS+(HARDWARE if args.hardware else []):
            path=ROOT/'reports'/name;data=json.loads(path.read_text(encoding='utf-8'))
            stale=[p for p,h in declared_hashes(data,name).items() if sha(ROOT/p)!=h]
            if args.force or stale or not accepted(name,data):
                print(script,'rerun for',','.join(stale),flush=True)
                log=logs/(name+'.log')
                with log.open('wb') as stream:
                    done=subprocess.run([sys.executable,str(ROOT/'tests'/script),*extra],cwd=ROOT,stdout=stream,stderr=subprocess.STDOUT)
                if done.returncode:
                    print(log.read_text(encoding='utf-8',errors='replace')[-7000:]);raise RuntimeError(script+' failed')
                data=json.loads(path.read_text(encoding='utf-8'))
            data,normalized=canonical_report(path,translations)
            if normalized['beforeSha256']!=normalized['afterSha256']:normalizations.append(normalized)
            assert accepted(name,data),(name,data['status'])
            assert all(sha(ROOT/p)==h for p,h in declared_hashes(data,name).items()),name+' stale after rerun'
            before=subprocess.run(['git','show',BASE+':reports/'+name],cwd=ROOT,capture_output=True)
            count=None
            if not before.returncode:
                a,b=hashes(json.loads(before.stdout)),hashes(data)
                assert a==b,(name,'image changed',[(k,a.get(k),b.get(k)) for k in set(a)|set(b) if a.get(k)!=b.get(k)][:8])
                count=len(a)
            report['jobs'].append({'report':name,'script':script,'arguments':extra,
                'rerun':args.force or bool(stale) or previous.get(name,{}).get('rerun',False),
                'reportSha256':sha(path),'baselineImageHashEntriesMatched':count,'status':data['status']})
            output.write_bytes((json.dumps(report,indent=2)+'\n').encode())
            print(script,'passed;',count,'baseline image hash entries unchanged',flush=True)
        report['summary']={'reports':len(report['jobs']),'baselineImageHashEntriesMatched':sum(r['baselineImageHashEntriesMatched'] or 0 for r in report['jobs'])}
        report['status']='passed'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:output.write_bytes((json.dumps(report,indent=2)+'\n').encode())


if __name__=='__main__':main()
