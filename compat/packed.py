"""Reject packed-field address escapes that lose the compiler's alignment info.

A VAR parameter declared as the packed record type retains byte alignment.
A VAR DWord or ordinary record does not. Copies through a temporary would
change aliasing semantics, so this adapter refuses uncertain calls instead.
"""


def guard_packed_arguments(tokens,path,aliases,external_records=(),char_aliases=()):
    from .frontend import CompatibilityError
    from .records import record_definitions
    from .strings import declaration_names
    definitions=record_definitions(tokens,aliases,char_aliases)
    tables=dict(external_records)
    for d in definitions:
        if d['name'] in tables and tables[d['name']]!=d['fields']:tables[d['name']]=None
        else:tables[d['name']]=d['fields']
    def packed(kind):
        table=tables.get(kind)
        return bool(table and table.get('',())[:2]==('layout',True))
    if not any(packed(kind) for kind in tables):return
    keys=[t.text.lower() for t in tokens]
    ignored={i for d in definitions for i in range(d['start'],d['end']+1)}
    def fail(i,message):raise CompatibilityError(path,tokens[i],'MP020',message)
    bindings={}
    for i,key in enumerate(keys[:-1]):
        if i in ignored or key!=':':continue
        kind=keys[i+1]
        if kind in tables:
            for n in declaration_names(tokens,i):
                name=keys[n]
                if name in bindings and bindings[name]!=kind:
                    fail(n,'Record name has conflicting types; packed alignment cannot be resolved')
                bindings[name]=kind
    # Pointer/array traversal needs a full type resolver; do not imply support
    # merely because FPC accepts the original syntax.
    containing={kind for kind in tables if packed(kind)}
    while True:
        expanded=containing|{kind for kind,table in tables.items() if table and
            any(desc[0]=='named' and desc[1] in containing for desc in table.values())}
        if expanded==containing:break
        containing=expanded
    for i,key in enumerate(keys[:-1]):
        if keys[i+1] in containing and key in ('^','of'):
            # OF also appears in CASE; only a known record type matters here.
            fail(i,'Pointers/arrays of records containing packed fields require typed alignment tracking')
        if i and key in containing and keys[i-1]=='=':
            fail(i,'Aliases of records containing packed fields require typed alignment tracking')
    stack=[]
    contexts={}
    for i,key in enumerate(keys):
        contexts[i]=list(stack)
        if key=='(':stack.append((i,keys[i-1] if i and tokens[i-1].kind=='id' else None))
        elif key==')' and stack:stack.pop()
    scalar_values={'byte','word','dword','integer','longint','uint64','int64','real','extended','char','boolean'}
    safe_intrinsics={'sizeof','length','lo','hi','higher','highest'}
    for i,kind in [(i,bindings[k]) for i,k in enumerate(keys) if k in bindings and i not in ignored]:
        if i and keys[i-1] in ('.','^'):continue
        first=j=i;unaligned=False;descriptor=None
        while j+2<len(keys):
            # A grouped root is still the same addressable expression:
            # ((box).item).wordField, including its original packing.
            left,right=first,j
            while left and right+1<len(keys) and keys[left-1]=='(' and keys[right+1]==')':
                left-=1;right+=1
            if right+2>=len(keys) or keys[right+1]!='.' or tokens[right+2].kind!='id':
                break
            if left<first and left and tokens[left-1].kind=='id' and keys[left-1] in containing:
                fail(left-1,'A cast before packed field access requires typed alignment tracking')
            first,j=left,right
            unaligned=unaligned or packed(kind)
            table=tables.get(kind)
            descriptor=table.get(keys[j+2]) if table else None
            j+=2
            if descriptor and descriptor[0]=='named':kind=descriptor[1]
            else:kind=None
        while j+1<len(keys) and keys[j+1]=='[':
            depth=1;j+=2
            while j<len(keys) and depth:
                if keys[j]=='[':depth+=1
                if keys[j]==']':depth-=1
                j+=1
            j-=1
        if j==i or not unaligned:continue
        safe=bool(descriptor and (descriptor[0] in ('string','char_array') or
            descriptor[0]=='named' and (descriptor[1] in ('byte','char','short') or packed(descriptor[1])) or
            descriptor[0]=='other' and descriptor[1][-2:]==('of','byte')))
        if safe:continue
        calls=[(p,name) for p,name in contexts[i] if name and name not in ('if','while','until','case')]
        # Parentheses around a complete lvalue cannot hide the address
        # operator. Keep the original argument boundaries for VAR checks.
        while first and keys[first-1]=='(':
            first-=1
        if first and keys[first-1]=='@':
            # Integer-address inspection is used by SizeOf/offset probes.
            # Recasting integers back into typed pointers remains outside the
            # supported contract; no whole-program pointer provenance is claimed.
            if calls and calls[-1][1] in ('dword','uint64') and all(name in scalar_values|safe_intrinsics for _,name in calls):continue
            fail(i,'Address of a potentially unaligned packed field cannot escape as an ordinary typed pointer')
        if calls:
            opening,name=calls[-1]
            # Only a complete field argument can bind to VAR. Arithmetic
            # expressions become values and the compiler rejects VAR binding.
            if keys[i-1] in ('(',',') and j+1<len(keys) and keys[j+1] in (',',')'):
                if all(n in scalar_values|safe_intrinsics for _,n in calls):continue
                fail(i,'Passing a potentially unaligned packed field to a routine loses alignment; pass the whole packed record or copy through an aligned local variable')
