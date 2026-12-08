"""Bounded parameterless NOP statements lowered to a fixed trusted ASM block."""
from .callback_project import Module

def lower_nop(tokens,path,project=None,approved_assembly=()):
    from .frontend import CompatibilityError
    keys=[t.text.lower() for t in tokens]
    positions=[i for i,t in enumerate(tokens) if t.kind=='id' and keys[i]=='nop']
    if not positions or any(key=='asm' and token.start not in approved_assembly for key,token in zip(keys,tokens)):
        return []  # Unsupported original ASM retains MP009.
    preceding={'begin',';','then','else','do','repeat'}
    following={';','end','else','until'}
    candidates=[i for i in positions if i and keys[i-1] in preceding and i+1<len(keys)
                and (keys[i+1] in following or keys[i+1]=='(')]
    if not candidates:return []  # Ordinary identifiers are not globally reserved.
    def fail(i,message):raise CompatibilityError(path,tokens[i],'MP027',message)
    if set(candidates)!=set(positions):fail(next(i for i in positions if i not in candidates),'NOP intrinsic mixed with declarations, qualified access or unverified expression scope')
    if any(k in ('with','class','object','label') for k in keys):fail(candidates[0],'NOP in WITH/object/class/label scope requires full name resolution')
    local=Module(tokens,path)
    for dependency,position in local.imports:
        owners=[m for m in getattr(project,'modules',[]) if m.is_unit and m.name==dependency]
        if len(owners)!=1:fail(position,'NOP requires a unique source for each direct USES unit')
        owner=owners[0]
        if any(owner.public(i) and t.kind=='id' and t.text.lower()=='nop' for i,t in enumerate(owner.tokens)):
            fail(candidates[0],'Imported public NOP declaration is ambiguous with the intrinsic')
    edits=[]
    for i in candidates:
        if keys[i+1]=='(':
            if i+3>=len(keys) or keys[i+2]!=')' or keys[i+3] not in following:
                fail(i,'NOP accepts no arguments and must be a complete statement')
            # Keep whitespace/comments between the empty parentheses.
            edits.extend([(tokens[i+1].start,tokens[i+1].end,''),(tokens[i+2].start,tokens[i+2].end,'')])
        edits.append((tokens[i].start,tokens[i].end,'asm nop end'))
    return edits
