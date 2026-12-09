"""Validate the measured GOZ-G2T DTCM record and source overlays."""

import hashlib

from .aero15t_dtcm import dctm_declarations, type_graph


PROFILE = 'goz-g2t'
TARGET = 'STM32F767ZI'
RECORD_START, RECORD_END = 0x2000F000, 0x2000F4B8
LEGACY_FPSCR_SET_BITS = 0x00C00000
GRAPH_SHA256 = '3b6f33ea8f635ce36f7200e1df21699d70787066ed0b2fd81ed06ad247cf61c0'
PERF = {name:(i*4,'dword') for i,name in enumerate(
    ('mainstatus','inpphys','inpprog','inpmask','inpuser','outphys','outprog','outmask','outuser'))}
PERF.update(winstate=(36,'word'),winstateind=(38,'integer'),wincontrol=(40,'word'),
            wincontrolind=(42,'integer'),ssafetyfailure=(3,'byte'))
CAN = {'mainstatus0':(0,'dword')}


def fail(reason):
    raise ValueError(f'DTCM001: --dtcm-layout {PROFILE} {reason}')


def validate_legacy_fpscr(target, fpu, layout):
    if target!=TARGET or fpu=='SOFT' or layout!=PROFILE:
        raise ValueError(f'FP001: --goz-g2t-legacy-fpscr requires {TARGET} hardware FPU and --dtcm-layout {PROFILE}')


def checked_overlays(module, overlays):
    from .absolute_ram import SCALARS, bind_absolute_ram

    for name,(_,kind) in overlays.items():
        declarations = [i for i in module.declarations if module.keys[i]==name and module.public(i)]
        if len(declarations)!=1 or module.keys[declarations[0]+1:declarations[0]+4]!=[':',kind,';']:
            fail(f'requires exactly one public {module.name}.{name} declaration of type {kind}')
    bindings,_,covered,clear = bind_absolute_ram(module.tokens,module.path,TARGET)
    expected = {name.upper():(RECORD_START+offset,8*SCALARS[kind][0]) for name,(offset,kind) in overlays.items()}
    if bindings!=expected or clear or len(covered)!=len(expected):
        fail(f'requires the measured {module.name} overlays')
    return covered


def verify_project(target,modules):
    if target!=TARGET:
        fail(f'requires {TARGET}')
    owners = {}
    for name in ('umainvar','uperf','ucandrive'):
        matches = [unit for unit in modules if unit.is_unit and unit.name==name]
        if len(matches)!=1:
            fail(f'requires exactly one {name} owner')
        owners[name], = matches
    main = owners['umainvar']
    names = [i for i in main.declarations if main.public(i) and main.keys[i]=='mainvar']
    if len(names)!=1:
        fail('requires exactly one public MainVar declaration')
    position, = names
    if main.keys[position:position+7]!=['mainvar',':','tmainvar',';','absolute','0x2000f000',';']:
        fail('requires the measured MainVar DTCM record')
    try:
        graph,_ = type_graph({unit.name:unit for unit in modules if unit.is_unit})
    except (AssertionError, KeyError, ValueError, IndexError):
        fail('requires the measured graph of 16 MainVar types')
    if hashlib.sha256(graph.encode('utf-8')).hexdigest()!=GRAPH_SHA256:
        fail('requires the measured graph of 16 MainVar types')
    perf, can = owners['uperf'], owners['ucandrive']
    expected = {main.path:{main.tokens[position+4].start},perf.path:checked_overlays(perf,PERF),
                can.path:checked_overlays(can,CAN)}
    for module in modules:
        if set(dctm_declarations(module))!=expected.get(module.path,set()):
            fail(f'found an extra or displaced DTCM declaration in {module.name}')
    return main.path
