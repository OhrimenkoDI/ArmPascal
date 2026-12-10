"""Named FPC equivalents for verified legacy scalar pointer declarations."""

POINTERS={'byte':'System.PByte','word':'System.PWord',
          'dword':'System.PLongWord','integer':'System.PSmallInt','char':'System.PAnsiChar'}


def lower_pointers(tokens,path,project_callbacks=None):
    from .frontend import CompatibilityError
    from .with_scopes import guard_pointer_with
    guard_pointer_with(tokens,path)
    keys=[t.text.lower() for t in tokens]
    from .callbacks import lower_callbacks
    edits, verified_callbacks = lower_callbacks(tokens,path,project_callbacks)
    candidates=[i for i in range(1,len(tokens)-1) if keys[i]=='^' and
                keys[i-1] in (':','=') and keys[i+1] in POINTERS]
    if not candidates:return edits
    def fail(i,message):raise CompatibilityError(path,tokens[i],'MP018',message)
    # A pointer to a procedural type has different indirection/ABI questions;
    # enabling its anonymous arguments must not imply callback compatibility.
    for i,key in enumerate(keys[:-1]):
        if key not in ('function','procedure') or keys[i+1]!='(' or i in verified_callbacks:continue
        depth=0;end=i+1
        for j in range(i+1,len(tokens)):
            if keys[j]=='(':depth+=1
            if keys[j]==')':depth-=1
            if depth==0:
                end=next((k for k in range(j+1,len(tokens)) if keys[k]==';'),len(tokens));break
        if any(i<c<end for c in candidates):fail(i,'Anonymous pointers inside procedural types require separately verified callback ABI')
    names={keys[i+1] for i in candidates}
    for i in range(1,len(tokens)-1):
        if keys[i] in names and keys[i+1]=='=' and keys[i-1] in ('type',';'):
            fail(i,'A scalar pointer base type is shadowed by a local type declaration')
    for i in candidates:
        # Edit each token separately; comments and source positions survive.
        edits.append((tokens[i].start,tokens[i].end,POINTERS[keys[i+1]]))
        edits.append((tokens[i+1].start,tokens[i+1].end,''))
    return edits
