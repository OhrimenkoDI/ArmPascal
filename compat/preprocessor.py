"""Bounded conditional preprocessing; blanking preserves every source coordinate."""
import re
import hashlib
from bisect import bisect_right
from .frontend import CompatibilityError, Token, tokenize

IDENTIFIER=re.compile(r'[A-Za-z_][A-Za-z0-9_]*\Z')


def flags_from_pld(text,path='<defines>'):
    flags=set()
    offset=0
    for row,line in enumerate(text.splitlines(keepends=True),1):
        value=line.strip()
        if value.startswith('//'):value=''
        if value:
            if not IDENTIFIER.fullmatch(value):
                raise CompatibilityError(path,Token('',value,offset,offset+len(line),row,1),
                                         'PP002','Expected one plain flag per PLD line; values/macros are unsupported')
            flags.add(value.lower())
        offset+=len(line)
    return flags


def normalize_flags(flags):
    result=set()
    for flag in flags:
        if not isinstance(flag,str) or not IDENTIFIER.fullmatch(flag):
            raise ValueError('PP002: Invalid conditional flag: '+repr(flag))
        result.add(flag.lower())
    return result


def module_end_before_tail(text, path):
    """mPARM parses one unit or program after preprocessing the entire file."""
    significant = [token for token in tokenize(text, path) if token.kind not in ('space', 'comment')]
    if not significant or significant[0].text.lower() not in ('unit', 'program'):
        return None
    for end, dot in zip(significant, significant[1:-1]):
        if end.text.lower() == 'end' and dot.text == '.':
            return dot
    return None


def preprocess(source,path='<source>',defines=(),*,include_loader=None,known_flags=(),_chain=()):
    path=str(path)
    if path in _chain or len(_chain)>=16:
        raise ValueError('PP005: Include cycle or nesting limit: '+path)
    flags=normalize_flags(defines)
    known=normalize_flags(known_flags)|flags
    stack=[];active=True;chunks=[];count=0;segments=[];size=0;includes=[];fpu_directives=[];origins={path:source}
    def append(text,file,start,end):
        nonlocal size
        if not text:return
        if segments and segments[-1][2]==file and segments[-1][4]==start and segments[-1][1]-segments[-1][0]==segments[-1][4]-segments[-1][3] and len(text)==end-start:
            segments[-1][1]+=len(text);segments[-1][4]=end
        else:segments.append([size,size+len(text),file,start,end])
        chunks.append(text);size+=len(text)
        if size>2*1024*1024:raise ValueError('PP005: Expanded source exceeds 2 MiB limit')
    def blank(text):return ''.join(c if c.isspace() else ' ' for c in text)
    def error(token,message,code='PP001'):
        raise CompatibilityError(path,token,code,message)
    for token in tokenize(source,path):
        if token.kind!='directive':
            append(token.text if active else blank(token.text),path,token.start,token.end);continue
        count+=1
        if not token.text.startswith('{$'):
            error(token,'Only brace-form conditional directives are verified','PP003')
        parts=token.text[2:-1].strip().split()
        if not parts:error(token,'Empty compiler directive')
        name=parts[0].lower();args=parts[1:]
        if name in ('ifdef','ifndef','define','undef'):
            if len(args)!=1 or not IDENTIFIER.fullmatch(args[0]):
                error(token,'Expected exactly one flag identifier after '+name)
            flag=args[0].lower()
            if active and name in ('ifdef','ifndef') and flag not in flags and flag not in known and (flag.startswith('__') or flag.startswith('stm32')):
                error(token,'Implicit device/compiler flags require an explicit --define: '+args[0],'PP004')
        elif name in ('else','endif'):
            if args:error(token,'Unexpected argument after '+name)
        elif name == 'fputype':
            if active:
                if len(args)!=1 or not IDENTIFIER.fullmatch(args[0]):
                    error(token,'Expected one FPUTYPE mode','TARGET003')
                fpu_directives.append({'mode':args[0].upper(),'path':path,'line':token.line,'column':token.column})
            append(blank(token.text),path,token.start,token.end)
            continue
        elif name in ('include','i'):
            append(blank(token.text),path,token.start,token.end)
            if not active:continue
            if include_loader is None:error(token,'Include resolver is not configured','MP011')
            argument=token.text[2:-1].strip()[len(parts[0]):].strip()
            match=re.fullmatch(r'"([^"\r\n]+)"|([^\s"\r\n]+)',argument)
            if not match:error(token,'Expected one include filename, optionally double-quoted')
            filename=match[1] or match[2]
            try:child_path,child_source=include_loader(path,filename)
            except (ValueError,OSError) as exc:error(token,str(exc),'PP005')
            try:
                child,info=preprocess(child_source,str(child_path),flags,include_loader=include_loader,known_flags=known,_chain=(*_chain,path))
            except ValueError as exc:
                if isinstance(exc,CompatibilityError):raise
                error(token,str(exc),'PP005')
            try:validate_constants(child,str(child_path))
            except CompatibilityError as exc:raise remap_error(exc,info) from exc
            append('\n',path,token.start,token.start)
            for gs,ge,file,os,oe in info['segments']:append(child[gs:ge],file,os,oe)
            append('\n',path,token.start,token.start)
            origins.update(info['origins'])
            includes.append({'path':str(child_path),'sourceSha256':hashlib.sha256(child_source.encode('utf-8')).hexdigest(),
                             'includedFrom':path,'line':token.line})
            includes.extend(info['includes'])
            fpu_directives.extend(info.get('fpuDirectives',()))
            flags=set(info['finalLocalFlags'])
            known=set(info['knownFlags'])
            continue
        else:
            error(token,'Unsupported compiler directive: '+name,'MP011')
        if name in ('ifdef','ifndef'):
            condition=flag in flags
            if name=='ifndef':condition=not condition
            stack.append({'parent':active,'condition':condition,'else':False,'token':token})
            active=active and condition
        elif name=='else':
            if not stack:error(token,'ELSE without IFDEF/IFNDEF')
            frame=stack[-1]
            if frame['else']:error(token,'Duplicate ELSE')
            frame['else']=True;active=frame['parent'] and not frame['condition']
        elif name=='endif':
            if not stack:error(token,'ENDIF without IFDEF/IFNDEF')
            active=stack.pop()['parent']
        elif active:
            known.add(flag)
            if name=='define':flags.add(flag)
            else:flags.discard(flag)
        append(blank(token.text),path,token.start,token.end)
    if stack:error(stack[-1]['token'],'Unclosed IFDEF/IFNDEF in this source file')
    text=''.join(chunks)
    if not includes:assert len(text)==len(source)
    info = {'directives':count,'initialFlags':sorted(normalize_flags(defines)),
            'finalLocalFlags':sorted(flags),'policy':'local flags per source; mapped constant includes',
            'includes':includes,'segments':segments,'origins':origins,'text':text,'knownFlags':sorted(known),
            **({'fpuDirectives':fpu_directives} if fpu_directives else {})}
    if not _chain:
        dot = module_end_before_tail(text, path)
        if dot:
            file, line, column = source_location(info, dot.line, dot.column)
            info['ignoredAfterModuleEnd'] = {'path': file, 'line': line, 'column': column}
            text = text[:dot.end] + blank(text[dot.end:])
            info['text'] = text
    return text, info


def validate_constants(text,path):
    """Only complete untyped constant declarations are enabled in include files."""
    tokens=[t for t in tokenize(text,path) if t.kind not in ('space','comment')]
    i=0;section=False
    while i<len(tokens):
        token=tokens[i]
        if token.text.lower()=='const':section=True;i+=1;continue
        if not section or token.kind!='id' or i+1>=len(tokens) or tokens[i+1].text!='=':
            raise CompatibilityError(path,token,'PP006','Include supports complete untyped CONST declarations only')
        i+=2;start=i;depth=[]
        while i<len(tokens) and (depth or tokens[i].text!=';'):
            t=tokens[i]
            if t.text in ('(', '['):depth.append(t.text)
            elif t.text in (')',']'):
                if not depth or depth.pop()!=('(' if t.text==')' else '['):
                    raise CompatibilityError(path,t,'PP006','Unbalanced constant expression')
            if t.text==':=' or t.text.lower() in ('begin','end','procedure','function','implementation','program','unit','var','type','const'):
                raise CompatibilityError(path,t,'PP006','Include cannot contain statement or partial declaration')
            i+=1
        if i==start or i>=len(tokens):
            raise CompatibilityError(path,token,'PP006','Include must finish each constant with a semicolon')
        i+=1


def public_info(info):
    return {k:v for k,v in info.items() if k not in ('segments','origins','text','knownFlags')}


def insert_mapped_text(info, offset, addition):
    """Insert generated text anchored at the preceding source character."""
    before, after = [], []
    width = len(addition)
    anchor = None
    for start, end, path, original, original_end in info['segments']:
        if end <= offset:
            before.append([start, end, path, original, original_end])
            anchor = (path, original_end)
        elif start >= offset:
            after.append([start + width, end + width, path, original, original_end])
        else:
            mapped = original + offset - start if end - start == original_end - original else original
            before.append([start, offset, path, original, mapped])
            after.append([offset + width, end + width, path, mapped, original_end])
            anchor = (path, mapped)
    path, original = anchor
    text = info['text'][:offset] + addition + info['text'][offset:]
    segments = [*before, [offset, offset + width, path, original, original], *after]
    return text, {**info, 'text': text, 'segments': segments}


def replace_mapped_text(info, edits):
    """Apply bounded source edits while preserving line and column provenance."""
    text=info['text']
    for start,end,_ in edits:
        if start!=end:
            blank=''.join(character if character.isspace() else ' ' for character in text[start:end])
            text=text[:start]+blank+text[end:]
    mapping={**info,'text':text}
    for start,_,replacement in sorted(edits,reverse=True):
        if replacement:
            text,mapping=insert_mapped_text(mapping,start,replacement)
    return text,mapping


def map_source_edits(info,path,edits):
    """Locate original source edits after include expansion and mapped rewrites."""
    usable=[(start,end,original,original_end) for start,end,owner,original,original_end in info['segments']
            if owner==path and end-start==original_end-original and end>start]

    def locate(offset):
        for start,_,original,original_end in usable:
            if original<=offset<original_end:
                return start+offset-original
        if usable and offset==usable[-1][3]:
            return usable[-1][1]
        raise ValueError(f'FIX001: no generated source location for {path} offset {offset}')

    result=[]
    for start,end,replacement in edits:
        first=locate(start)
        last=locate(end-1)+1 if end>start else first
        if last-first!=end-start:
            raise ValueError(f'FIX001: source fix overlaps an earlier rewrite in {path} at offset {start}')
        result.append((first,last,replacement))
    return result


def remap_error(exc,info):
    path,line,column=source_location(info,exc.line,exc.column)
    return CompatibilityError(path,Token('','',0,0,line,column),exc.code,exc.message)


def source_location(info,line,column):
    text=info['text'];starts=[0]+[m.end() for m in re.finditer('\n',text)]
    offset=min(len(text),starts[min(max(line-1,0),len(starts)-1)]+max(column-1,0))
    if not info['segments']:return next(iter(info['origins'])),1,1
    gs,ge,path,os,oe=info['segments'][max(0,bisect_right([s[0] for s in info['segments']],offset)-1)]
    position=os+min(offset-gs,oe-os) if ge-gs==oe-os else os
    prefix=info['origins'][path][:position]
    return path,prefix.count('\n')+1,len(prefix.rsplit('\n',1)[-1])+1
