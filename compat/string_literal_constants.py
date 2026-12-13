"""Fold untyped literal strings and aliases without changing their storage."""

from .capacities import CapacityConstants
from .literals import constant_string
from .sbit_bindings import named_with_scopes, public_names


class LiteralStringConstants:
    def __init__(self, module, project, constants):
        self.module=module
        self.project=project
        self.constants=constants
        self.positions={token.start:i for i,token in enumerate(module.tokens)}
        self.with_ranges=named_with_scopes(module)
        self.units={}
        for owner in getattr(project,'modules',()):
            if owner.is_unit:
                self.units.setdefault(owner.name,[]).append(owner)

    def literal(self, token, traces=None):
        if self.with_ranges is None:
            raise ValueError('String constant in unresolved WITH scope')
        index=self.positions[token.start]
        if any(start<=index<=end for start,end in self.with_ranges):
            raise ValueError('String constant in WITH scope')
        return self.resolve(self.module,self.constants,token.text.casefold(),index,(),traces)

    def foreign(self, owner):
        cache=self.project.literal_constant_units
        if id(owner) not in cache:
            cache[id(owner)]=(CapacityConstants(owner.tokens),public_names(owner))
        return cache[id(owner)]

    def resolve(self, module, constants, name, use, chain, traces):
        key=module.path,name
        if key in chain or len(chain)>=32:
            raise ValueError('Cyclic or excessive string constant aliases')
        from .const_pointers import enum_declarations
        if not hasattr(constants, 'shadowing_enums'):
            constants.shadowing_enums = {module.keys[i] for i in enum_declarations(module)}
        if name in constants.shadowed or name in constants.shadowing_enums:
            raise ValueError('String constant is shadowed')
        local=constants.definitions.get(name,())
        if local:
            if len(local)!=1 or local[0][0]>=use or local[0][1] is None:
                raise ValueError('String constant needs one visible untyped declaration')
            index, (first, end)=local[0]
            positions={token.start:j for j,token in enumerate(module.tokens[first:end],first)}
            value=constant_string(module.tokens[first:end],allow_single_code=True,
                                  resolve_name=lambda token: self.resolve(
                                      module,constants,token.text.casefold(),positions[token.start],chain+(key,),traces))
            if traces is not None:
                starts,names=traces
                names.add(name)
                starts.setdefault(module.path,set()).update(
                    token.start for token in module.tokens[first:end] if token.kind=='literal' or token.text=='#')
            return value

        candidates={}
        for dependency,index in module.imports:
            if module.public(use) and not module.public(index):
                continue
            for owner in self.units.get(dependency,()):
                owner_constants,exports=self.foreign(owner)
                if name in exports:
                    candidates[id(owner)]=(owner,owner_constants)
        if len(candidates)!=1:
            raise ValueError('String constant needs one visible declaration')
        (owner, owner_constants),=candidates.values()
        definitions=owner_constants.definitions.get(name,())
        if len(definitions)!=1 or not owner.public(definitions[0][0]):
            raise ValueError('Imported string constant must be public')
        return self.resolve(owner,owner_constants,name,owner.boundary,chain,traces)


def concatenation_literal_definitions(module, project, constants):
    if project is not None and project.literal_use_starts is not None:
        starts,names=project.literal_use_starts
        return starts.get(module.path,set()),names
    discovered={}
    names=set()
    for owner in getattr(project,'modules',(module,)):
        tokens,keys=owner.tokens,owner.keys
        candidates=[t for i,t in enumerate(tokens[1:-1],1)
                    if t.kind=='id' and keys[i-1]!='.' and (keys[i-1]=='+' or keys[i+1]=='+')]
        from .named_string_reference import calls
        candidates.extend(tokens[call+4] for call, *_ in calls(owner,project))
        if not candidates:
            continue
        scope=LiteralStringConstants(owner,project,constants if owner is module else CapacityConstants(tokens))
        probes=set()
        for candidate in candidates:
            position=scope.positions[candidate.start]
            key=candidate.text.casefold(),owner.public(position)
            if key in probes:
                continue
            if scope.with_ranges is not None and not any(first<=position<=last for first,last in scope.with_ranges):
                probes.add(key)
            trace,direct={},set()
            try:
                scope.literal(candidate,(trace,direct))
            except ValueError:
                continue
            names.update(direct)
            for path,starts in trace.items():
                discovered.setdefault(path,set()).update(starts)
    if project is not None:
        project.literal_use_starts=discovered,names
    return discovered.get(module.path,set()),names
