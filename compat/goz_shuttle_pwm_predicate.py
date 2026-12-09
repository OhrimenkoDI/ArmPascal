"""Pin the eager SetDC/ready-bit predicate in GOZ-Shuttle PWM."""

from .eth_mmio_f767 import pin_sources


FIX='goz-shuttle-pwm-predicate'
TARGET='STM32F767ZI'
MODULES={'upwm':'4250a26498f6e1053343c2d2a0f3d96e9705e0f36f31a1b9770dea3ef3645c35',
         'uperf':'3ed1e26171b15c1280c1bc614445b08ce58578af5e35a1be420a072d55f1703f'}
CONDITION='if ( setdc = 0 ) or ( not ixkf1ready ) then begin'.split()


def fail(reason):
    raise ValueError(f'FIX001: {FIX} {reason}')


def plan(inputs,sources):
    pinned=pin_sources(inputs,sources,MODULES,fail)
    return {'id':FIX,'stage':'frontend','version':1,'source':pinned['upwm'],'modules':pinned,
            'sha256':MODULES['upwm'],'behavior':'Preserve the eager readiness and drive-mode comparison'}


def verify_project(modules,applied,target):
    selected=next((fix for fix in applied if fix['id']==FIX),None)
    if selected is None:
        return {}
    if target!=TARGET:
        fail(f'requires {TARGET}')
    active={m.name:m for m in modules if m.is_unit and selected['modules'].get(m.name)==m.path}
    if active.keys()!=MODULES.keys():
        fail('requires both verified active units')
    pwm=active['upwm']
    if ('with' in pwm.keys or sum(pwm.keys[i:i+len(CONDITION)]==CONDITION for i in range(len(pwm.keys)))!=1
            or {(unit,pwm.public(index)) for unit,index in pwm.imports}!={('uperf',True)}):
        fail('requires the unshadowed verified PWMRamp condition')
    return {pwm.path:{}}
