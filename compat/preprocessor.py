"""Bounded conditional preprocessing; blanking preserves every source coordinate."""
import re
from .frontend import CompatibilityError, Token, tokenize

IDENTIFIER=re.compile(r'[A-Za-z_][A-Za-z0-9_]*\Z')


def flags_from_pld(text,path='<defines>'):
    flags=set()
    offset=0
    for row,line in enumerate(text.splitlines(keepends=True),1):
        value=line.split('//',1)[0].strip()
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


def preprocess(source,path='<source>',defines=()):
    flags=normalize_flags(defines)
    stack=[];active=True;chunks=[];count=0
    def blank(text):return ''.join(c if c.isspace() else ' ' for c in text)
    def error(token,message,code='PP001'):
        raise CompatibilityError(path,token,code,message)
    for token in tokenize(source,path):
        if token.kind!='directive':
            chunks.append(token.text if active else blank(token.text));continue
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
            if active and name in ('ifdef','ifndef') and flag not in flags and (flag.startswith('__') or flag.startswith('stm32')):
                error(token,'Implicit device/compiler flags require an explicit --define: '+args[0],'PP004')
        elif name in ('else','endif'):
            if args:error(token,'Unexpected argument after '+name)
        elif name in ('include','i') and not active:
            # An excluded include never opens a file.
            chunks.append(blank(token.text));continue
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
            if name=='define':flags.add(flag)
            else:flags.discard(flag)
        chunks.append(blank(token.text))
    if stack:error(stack[-1]['token'],'Unclosed IFDEF/IFNDEF in this source file')
    text=''.join(chunks)
    assert len(text)==len(source)
    return text,{'directives':count,'initialFlags':sorted(normalize_flags(defines)),
                 'finalLocalFlags':sorted(flags),'policy':'local flags per source; source coordinates preserved'}
