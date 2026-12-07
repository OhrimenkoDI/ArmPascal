"""Explicit, checked selection of owned runtime units; never load .emcl files."""
from dataclasses import dataclass
from pathlib import Path
from .callback_project import Module
from .scoped_aliases import declared_names

ROOT=Path(__file__).resolve().parents[1]
LIBRARY_IDS=('gpio-f401',)


@dataclass(frozen=True)
class RuntimeLibrary:
    id: str
    unit: str
    source: Path
    names: frozenset[str]
    contract: str


def resolve_libraries(ids=(),target=None):
    result=[];seen=set()
    for name in ids:
        if name not in LIBRARY_IDS:raise ValueError('LIB001: Unknown owned runtime library: '+str(name))
        if name in seen:raise ValueError('LIB001: Duplicate runtime library selection: '+name)
        seen.add(name)
        if target not in ('STM32F401CC','STM32F401RC','STM32F401RE'):
            raise ValueError('LIB001: gpio-f401 requires an explicit STM32F401CC/RC/RE target')
        names={'gpio_digital_input','gpio_digital_output','gpioa_base','gpiob_base','gpioc_base'}
        names.update('_gpio_pinmask_'+str(i) for i in range(16))
        names.update(('_gpio_pinmask_low','_gpio_pinmask_high','_gpio_pinmask_all'))
        result.append(RuntimeLibrary(name,'MikroGPIOF401',ROOT/'libraries/stm32/MikroGPIOF401.pas',frozenset(names),
            'Uniform floating GPIO input/output; checked A/B/C base and 16-bit mask; explicit correction of native LOW/HIGH/ALL pull omission'))
    return tuple(result)


def validate_library_names(tokens,path,libraries):
    if not libraries:return
    from .frontend import CompatibilityError
    module=Module(tokens,path);keys=module.keys
    owned=set().union(*(lib.names|{lib.unit.lower()} for lib in libraries))
    def fail(i,message):raise CompatibilityError(path,tokens[i],'MP023',message)
    if module.name in owned:fail(1,'Module name conflicts with the selected owned runtime library')
    for index in sorted(declared_names(module)):
        if keys[index] in owned:fail(index,'Declaration shadows a selected runtime library identifier: '+tokens[index].text)
    for dep,index in module.imports:
        if dep in {lib.unit.lower() for lib in libraries}:
            fail(index,'The selected runtime unit is injected automatically; explicit runtime USES is not supported in legacy sources')
    for i in range(len(keys)-1):
        if keys[i:i+2]==['=','(']:
            end=next((j for j in range(i+2,len(keys)) if keys[j]==')'),len(keys))
            for j in range(i+2,end):
                if keys[j] in owned:fail(j,'Enum/aggregate names may shadow a selected runtime library identifier')
    if owned.intersection(keys) and any(k in ('with','class','object','label') for k in keys):
        i=next(i for i,k in enumerate(keys) if k in ('with','class','object','label'))
        fail(i,'Runtime library names in WITH/object/class/label scopes require a full scope checker')
