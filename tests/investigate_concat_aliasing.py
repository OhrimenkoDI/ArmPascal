"""Record native unsized-input failures, with and without hidden aliases."""
import json
import compare_targets as native
from run_record_strings import native_values
from emulator_version import engine_info
from compat.targets import TARGETS

def main():
    native.WORK=native.ROOT/'build/concat-alias-investigation'
    source=native.ROOT/'tests/fixtures/AliasedConcatProbe.mpas'
    text=source.read_text(encoding='ascii')
    distinct=native.WORK/'inputs/distinct'/source.name
    distinct.parent.mkdir(parents=True,exist_ok=True)
    distinct_text=text.replace('TextValue:string[64];','TextValue,OtherText:string[64];').replace("TextValue:='AB';","TextValue:='AB'; OtherText:='CD';").replace('JoinAlias(TextValue,TextValue,TextValue);','JoinAlias(TextValue,OtherText,OtherText);')
    assert distinct_text!=text
    distinct.write_bytes(distinct_text.replace('\n','\r\n').encode('ascii'))
    report={'status':'running','hardwareTested':False,'emulator':engine_info(),
            'probeSha256':native.sizes.sha(source),'targets':{}}
    for target in TARGETS.values():
        compiler=native.prepare_native(target)
        for label,probe in [('same_buffer',source),('distinct_buffers',distinct)]:
            out,built=native.build_native(compiler,target,probe,[],libraries=['__Lib_String.emcl'])
            row={'binSha256':built['sha256'],'inputs':built['inputHashes'],'probeSha256':native.sizes.sha(probe)}
            report['targets'][target.name+'-'+label]=row
            listing=(out/(source.stem+'.lst')).read_text(encoding='cp1251')
            start=listing.index('_JoinAlias:')
            stop=listing.index('; end of _JoinAlias',start)
            row['joinProcedureListing']=listing[start:stop]
            try:
                row['values']=native_values(out,built,target,compiler,source.stem,2,0x600D0034)
                row['status']='completed'
            except RuntimeError as exc:
                row['status']='native execution fault';row['diagnostic']=str(exc)
            assert row['status']=='native execution fault' and 'partialResults=[123, 0]' in row['diagnostic'],row
            print(target.name,label,row['status'],flush=True)
    report['status']='native observations; not compatibility acceptance'
    (native.ROOT/'reports/concat-alias-investigation.json').write_text(json.dumps(report,indent=2)+'\n')

if __name__=='__main__':main()
