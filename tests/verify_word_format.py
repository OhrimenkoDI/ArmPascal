"""Verify deployed runtime matches the exhaustively tested reciprocal images."""
import json
import compare_word_format as bench
import apc

ROOT=bench.ROOT


def main():
    reference=ROOT/'reports/word-format-comparison.json'
    baseline=json.loads(reference.read_text())
    assert baseline['status']=='passed'
    source=ROOT/'tests/fixtures/WordFormatProbe.mpas'
    runtime=ROOT/'compat/runtime/MikroStrings.pas'
    assert bench.native.sizes.sha(source)==baseline['probeSha256']
    # The runtime may gain unrelated helpers. The decisive invariant below
    # remains byte-identical complete images on every target/profile, followed
    # by sampled execution against the previously exhaustive reference.
    reference_runtime_sha=baseline['runtimeSha256']['reciprocal']
    report={'status':'running','hardwareTested':False,
            'comparisonSha256':bench.native.sizes.sha(reference),
            'runtimeSha256':bench.native.sizes.sha(runtime),
            'referenceRuntimeSha256':reference_runtime_sha,
            'runtimeSourceIdentical':bench.native.sizes.sha(runtime)==reference_runtime_sha,
            'verification':'Complete binary SHA equality to exhaustive baseline on all targets/profiles; sampled execution repeated',
            'targets':{}}
    try:
        for name in baseline['targets']:
            target = bench.TARGETS[name]
            for profile in ['debug','release']:
                out=ROOT/'build/word-format-production'/target.name/profile
                built=apc.build(source,[],out,profile,target=target.name)
                expected=baseline['targets'][target.name]['variants']['reciprocal-'+profile]
                assert built['sha256']==expected['binSha256'],(target.name,profile,'image changed')
                sample=bench.execute(out,built,target,sample=True)
                assert sample==expected['sample']
                report['targets'][target.name+'-'+profile]={
                    'binSha256':built['sha256'],'identicalToExhaustiveImage':True,'sample':sample}
                print(target.name,profile,'production image identical; sampled execution passed',flush=True)
        report['status']='passed'
    except Exception as exc:
        report['status']='failed';report['error']=str(exc);raise
    finally:
        (ROOT/'reports/word-format-production.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
