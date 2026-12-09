"""Bounded parameterless NOP statements lowered to a fixed trusted ASM block."""
from .callback_project import Module
from .with_scopes import named_label_positions,structured_with_end


def numeric_case_statements(tokens, keys, positions):
    numeric={i for i in positions if i>=3 and keys[i-1]==':' and tokens[i-2].kind in ('number','hex')}
    if not numeric:return set(),set()
    blocks=[]
    record_depth=0
    verified=set()
    for i,key in enumerate(keys):
        if key=='record':
            record_depth+=1
        if record_depth:
            if key=='end':record_depth-=1
            continue
        if i in numeric and blocks and blocks[-1]=='of' and keys[i-3] in ('of',';'):
            verified.add(i)
        if key in ('begin','case','try'):
            blocks.append(key)
        elif key=='of' and blocks and blocks[-1]=='case':
            blocks[-1]='of'
        elif key=='end' and blocks:
            blocks.pop()
    return numeric,verified

def lower_nop(tokens,path,project=None,approved_assembly=(),*,approved_with=None):
    from .frontend import CompatibilityError
    keys=[t.text.lower() for t in tokens]
    positions=[i for i,t in enumerate(tokens) if t.kind=='id' and keys[i]=='nop']
    if not positions or any(key=='asm' and token.start not in approved_assembly for key,token in zip(keys,tokens)):
        return []  # Unsupported original ASM retains MP009.
    preceding={'begin',';','then','else','do','repeat'}
    following={';','end','else','until'}
    numeric,choices=numeric_case_statements(tokens,keys,positions)
    candidates=[i for i in positions if i and (keys[i-1] in preceding or i in choices) and i+1<len(keys)
                and (keys[i+1] in following or keys[i+1]=='(')]
    def fail(i,message):raise CompatibilityError(path,tokens[i],'MP027',message)
    invalid_numeric=numeric-set(candidates)
    if invalid_numeric:fail(min(invalid_numeric),'Numeric NOP labels require a complete single CASE alternative')
    if not candidates:return []  # Ordinary identifiers are not globally reserved.
    if set(candidates)!=set(positions):fail(next(i for i in positions if i not in candidates),'NOP intrinsic mixed with declarations, qualified access or unverified expression scope')
    if any(k in ('class','object') for k in keys):fail(candidates[0],'NOP in object/class scope requires full name resolution')
    for i,key in enumerate(keys):
        if key=='label' and named_label_positions(tokens,keys,i) is None:
            fail(i,'NOP requires a verified named LABEL list')
        if key=='with':
            end=structured_with_end(tokens,keys,i,approved_with)
            if end is None or any(i<position<end for position in candidates):
                fail(i,'NOP cannot be resolved in this WITH scope')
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
