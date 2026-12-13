"""Compile an optional FPC patch from pinned sources without changing the installed compiler."""
import json
import os
import subprocess

import check_spill_slots as slots

ROOT = slots.ROOT


def compile_trial(work,base,diff,relative,*,instrument=None):
    record = json.loads((ROOT/'reports/spill-pair-d195-20261213.json').read_bytes())
    host = base/'source/compiler/ppc.exe'
    assert slots.builder.sha(host)==record['build']['hostSha256']
    stage = work/'trial'
    stage.mkdir()
    slots.builder.prepare(stage,ROOT/'fpc-arm/source')
    src = stage/'source'
    unit = src/relative
    unit.write_bytes(unit.read_bytes().replace(b'\r\n',b'\n'))
    subprocess.run(['git','apply','--no-index','-'],cwd=src,check=True,
                   input=diff.read_bytes().replace(b'\r\n',b'\n'),
                   env=dict(os.environ,GIT_CEILING_DIRECTORIES=str(stage)))
    if instrument:
        instrument(unit)
    units = stage/'units'
    units.mkdir()
    compiler = src/'compiler'
    with (stage/'cross.log').open('wb') as log:
        subprocess.run([host,'-O2','-n','-Fuarm','-Fusystems','-Fu'+str(base/'source/rtl/units/i386-win32'),
                        '-Fiarm','-FE.','-FU'+str(units),'-dRELEASE','-darm','-dGDB','-dBROWSERLOG',
                        '-oppcrossarm.exe','pp.pas'],cwd=compiler,check=True,stdout=log,stderr=subprocess.STDOUT)
    return compiler/'ppcrossarm.exe'
