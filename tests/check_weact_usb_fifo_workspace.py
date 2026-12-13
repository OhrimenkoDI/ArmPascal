"""Run the isolated Workspace build actions with no editor or ST-Link."""
import json
import subprocess
import sys
import check_weact_sd_workspace as ui
import weact_fifo_workspace as launcher
from build_weact_usb_fifo import EXPECTED, SOURCE, mini, sha
from project import MANIFEST, load

WORK = launcher.WORK/'workspace'
CLOCKS = {'04-SD_Test':('HSI 64','PLL1Q 48','HSI48','read-only'),
          '06-SPIFlash_Test':('HSI 64','PLL1Q 48 MHz SPI1','HCLK 64 MHz QUADSPI',
                              'HSI48','dual NOR read-only')}


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    source = mini.STM32CUBE/SOURCE
    assert sha(source)==EXPECTED
    baseline = json.loads((ui.ROOT/'reports/weact-usb-fifo-20261213.json').read_bytes())
    direct = {(v['project'],v['target'],v['profile']):v for v in baseline['native']}
    original = ui.mini_h743.command,ui.workspace.output_dir
    manifests = [folder/p/MANIFEST for folder in (ui.mini_h743.EXAMPLES,ui.mini_h743.H750_EXAMPLES)
                 for p in CLOCKS]
    before = {m:sha(m) for m in manifests}
    results = []
    with launcher.fifo_workspace():
        for path in manifests:
            cfg = load(path)
            for profile in ('release','debug'):
                out = ui.workspace.output_dir(path,cfg,profile)
                assert out==WORK/path.parent.name/cfg['target']/profile
                args = ui.mini_h743.command(path,cfg,profile,out)
                standard = original[0](path,cfg,profile,out)
                assert args[2]==str(launcher.BUILDER) and args[3:]==standard[3:]
        other = ui.mini_h743.EXAMPLES/'01-GPIO'/MANIFEST
        cfg = {'target':'STM32H743VI','source':'arm-pascal/main.pp','miniH743':{'variant':'01-GPIO'}}
        out = original[1](other,cfg,'debug')
        assert ui.workspace.output_dir(other,cfg,'debug')==out
        assert ui.mini_h743.command(other,cfg,'debug',out)==original[0](other,cfg,'debug',out)
        for example,clocks in CLOCKS.items():
            rows = ui.verify_workspace(example,WORK/example,clocks,use_launcher=True)
            for row in rows:
                key = example,row['target'],row['profile']
                ref = direct[key]
                folder = WORK.joinpath(*key)
                meta = json.loads((folder/'build-result.json').read_bytes())
                assert ref['binSha256']==row['binSha256']==sha(folder/'arm_pascal.bin')
                assert meta['flashBytes']==ref['flashBytes'] and meta['staticRamBytes']==ref['staticRamBytes']
                results.append(dict(project=example,flashBytes=meta['flashBytes'],
                                    staticRamBytes=meta['staticRamBytes'],**row))
    assert original==(ui.mini_h743.command,ui.workspace.output_dir)
    assert len(results)==len(direct)==8 and before=={m:sha(m) for m in manifests}
    assert sha(source)==EXPECTED
    # Invalid variant and a destination outside the workspace must fail before building.
    for extra in (['--variant','06-SPIFlash_Test'],['--output',str(launcher.WORK/'hal')]):
        r = subprocess.run([sys.executable,str(launcher.BUILDER),'04-SD_Test',*extra],
                           capture_output=True,text=True,timeout=10)
        assert r.returncode==2 and 'error:' in r.stderr
    (WORK/'verified.json').write_bytes((json.dumps(results,indent=2)+'\n').encode())


if __name__=='__main__':
    main()
