"""Prove the finite Real arithmetic preceding GOZ-G2T's two direction thresholds."""

from .const_pointers import enum_declarations
from .ram_scopes import ScalarScopes
from .record_members import has_storage_modifier, public_scalar_array_field
from .scoped_aliases import declared_names


FORM = ('3 : begin dfront := vlevel - mainvar . ai1uz1 ; dback := vlevel - mainvar . ai1uz2 ; '
        'ddun6t := ( dfront + dback ) / 2.0 ; '
        'if absr ( ddun6t ) < 300.0 then begin '
        'aruzparam [ 1 ] . setpointspeed := integer ( vspeed * 0.1 + '
        'sqrt ( absr ( ddun6t ) / 300.0 ) * vspeed * 0.9 ) ; '
        'end else begin aruzparam [ 1 ] . setpointspeed := vspeed ; end ; '
        'ox1frontup := ddun6t > 10.0 ; ox1frontdn := ddun6t < - 10.0 ;').split()
ABS_BODY = ('function absr ( vin : real ) : real ; begin '
            'if vin >= 0.0 then result := vin else result := - vin ; end ;').split()


def verified_thresholds(module, imports, resolve_field, project):
    if module.name!='umaincycle' or not module.is_unit:
        return {}, None
    keys = module.keys
    starts = [i for i in range(len(keys)) if keys[i:i+3]==FORM[:3] and keys[i:i+len(FORM)]==FORM]
    if len(starts)!=1 or 'goto' in keys:
        return {}, None
    start, = starts
    stop = start+len(FORM)
    protected = {'sqrt','absr','real','word','integer','system','mikrocompat'}
    if any(keys[i] in protected | {'aruzparam'} for i in declared_names(module) | enum_declarations(module)):
        return {}, None
    for unit,available,names in imports.values():
        if available>start:
            continue
        allowed = {'absr'} if unit.name=='ulibproc' else set()
        if protected.intersection(names)!=allowed:
            return {}, None
    abs_owner = imports.get('ulibproc')
    if abs_owner is None or abs_owner[1]>start:
        return {}, None
    library = abs_owner[0]
    if sum(library.keys[i:i+2]==['function','absr'] for i in range(len(library.keys)-1))!=2:
        return {}, None
    if sum(library.keys[i:i+len(ABS_BODY)]==ABS_BODY for i,key in enumerate(library.keys) if key=='function')!=1:
        return {}, None
    drives = [unit for unit,available,names in imports.values() if available<=start and 'aruzparam' in names]
    if len(drives)!=1 or drives[0].name!='ucandrive':
        return {}, None
    layout=public_scalar_array_field(drives[0],'aruzparam','setpointspeed','integer',project)
    if layout is None or not layout[1]<=1<=layout[2]:
        return {}, None

    def unsupported(_index,_message):
        raise ValueError

    try:
        scopes=ScalarScopes(module, {'integer':'integer','real':'real','word':'word'}, unsupported)
        verified = {}
        for name,kind,storage in (('dfront','integer','module'),('dback','integer','module'),
                                  ('ddun6t','real','module'),('vlevel','word','value-parameter'),
                                  ('vspeed','word','value-parameter')):
            sites = [i for i in range(start,stop) if keys[i]==name]
            binds = {scopes.resolve(i) for i in sites}
            if len(binds)!=1:
                return {}, None
            binding, = binds
            if (binding.kind!=kind or binding.storage!=storage or module.public(binding.declaration)
                    or has_storage_modifier(module,binding.declaration)):
                return {}, None
            verified[name] = binding
    except ValueError:
        return {}, None
    level = verified['vlevel']
    if keys[level.scope-1:level.scope+1]!=['procedure','step6hidro'] or verified['vspeed'].scope!=level.scope:
        return {}, None
    first,last=scopes.bodies[level.scope]
    if not first<start<stop<=last or keys[first+1:first+4]!=['case','step','of']:
        return {}, None
    real_sites = {i for i,key in enumerate(keys) if key=='ddun6t'} - {verified['ddun6t'].declaration}
    if real_sites != {i for i in range(start,stop) if keys[i]=='ddun6t'}:
        return {}, None
    if not all(resolve_field(i,i+3,'integer') is not None
               for i in range(start,stop-2) if keys[i:i+2]==['mainvar','.']):
        return {}, None
    comparisons = {i+2: (keys[i],keys[i+3],'-10.0' if keys[i+4]=='-' else '10.0') for i in range(start,stop-4)
                   if keys[i] in ('ox1frontup','ox1frontdn') and keys[i+1]==':='}
    first=start+FORM.index('integer')
    last=keys.index(';',first,stop)-1
    cast=('System.SmallInt(MikroCompat.MikroTruncPositiveSingleToWord(System.Single(vSpeed)*System.Single(0.1) + '
          'System.Sqrt(AbsR(dDun6t)/System.Single(300.0))*System.Single(vSpeed)*System.Single(0.9)))')
    return comparisons, (module.tokens[first].start,module.tokens[last].end,cast)
