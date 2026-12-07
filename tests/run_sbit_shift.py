"""Signed shift/OR accumulators used by HX711 and ADXL: native and production."""
import json
import compare_targets as native
import investigate_bits as oracle
from compat.targets import TARGETS
from emulator_version import engine_info
import apc

ROOT=native.ROOT;WORK=ROOT/'build/sbit-shift-tests'


def expected_values():
    shorts=[-32768,-32767,-16384,-1,0,1,16383,16384,32766,32767]
    longs=[-2147483648,-2147483647,-1073741824,-1,0,1,1073741823,1073741824,2147483646,2147483647]
    def fold(x,width,bit):
        value=((x<<1)|bit)&((1<<width)-1)
        if value&(1<<(width-1)):value-=1<<width
        return value&0xffffffff
    result=[]
    for small,large in zip(shorts,longs):result.extend([fold(small,16,0),fold(small,16,1),fold(large,32,0),fold(large,32,1)])
    return result+[fold(-16384,16,0),fold(-1073741824,32,1),0xffffffff,20]


def main(native_only=False):
    oracle.COUNT=44
    src=ROOT/'tests/fixtures/SBitShiftProbe.mpas';text=src.read_text(encoding='ascii')
    inputs=WORK/'inputs';inputs.mkdir(parents=True,exist_ok=True)
    ns=inputs/'NativeBitProbe.mpas';ns.write_bytes(src.read_bytes())
    fs=inputs/'ExplicitBitPort.mpas';fs.write_bytes(text.replace('program NativeBitProbe;','program ExplicitBitPort;',1).replace('\n','\r\n').encode('ascii'))
    native.WORK=WORK/'native';expected=expected_values()
    tracked=['tests/run_sbit_shift.py','tests/fixtures/SBitShiftProbe.mpas','compat/sbits.py','compat/ram_scopes.py','compat/frontend.py',
        'compat/sbit_bindings.py','compat/gpio.py','apc.py','tests/investigate_bits.py']
    report={'status':'running','hardwareTested':False,'nativeOnly':native_only,'emulator':engine_info(),
        'fpcSha256':native.sizes.sha(ROOT/'fpc-arm/source/compiler/ppcrossarm.exe'),
        'sourceHashes':{p:native.sizes.sha(ROOT/p) for p in tracked},'targets':{},'expected':expected,
        'scope':'Exact self := (self shl 1) or GPIO-bit idiom for legacy Integer/LongInt; signed boundary values, local shadowing of ordinary accumulator, VAR parameter. Synthetic probe, not full sensor driver. Actual ARM in emulator, no hardware/concurrency.'}
    try:
        for target in TARGETS.values():
            compiler=native.prepare_native(target);row=report['targets'][target.name]={};trace=None
            for label,options in [('native',()),('native-O5-SSA',('-O11111115','-SSA'))]:
                native.WORK=WORK/'native'/label
                out,built=native.build_native(compiler,target,ns,[],options=options)
                data=oracle.observe(out,built,target,compiler)
                assert data['values']==expected,(target.name,label,data['values'],expected)
                assert data['inputReads']==42
                if trace is None:trace=oracle.normalize(data['trace'])
                else:assert oracle.normalize(data['trace'])==trace
                row[label]={'binSha256':built['sha256'],'flashBytes':built['flashBinBytes'],
                    'staticRamBytes':built['staticRamBytes'],'compilerInputs':built['inputHashes'],**data}
            if not native_only:
                for profile in ('debug','release'):
                    out=WORK/target.name/profile;built=apc.build(fs,[],out,profile,target=target.name)
                    data=oracle.observe(out,built,target,compiler,fpc=True)
                    assert data['values']==expected,(target.name,profile,data['values'],expected)
                    assert oracle.normalize(data['trace'])==trace,(target.name,profile,'MMIO')
                    row[profile]={'binSha256':built['sha256'],'flashBytes':built['flashBytes'],
                        'staticRamBytes':built['staticRamBytes'],**data}
            print(target.name,'signed shift/OR boundaries, local/VAR, ordered reads pass',flush=True)
        report['status']='passed'
    except Exception as exc:report['status']='failed';report['error']=str(exc);raise
    finally:(ROOT/('build/sbit-shift-native-oracle.json' if native_only else 'reports/sbit-shift-tests.json')).write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')


if __name__=='__main__':
    import sys
    main('--native-only' in sys.argv)
