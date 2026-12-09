"""Share the proven read-only command prefix checks in GOZ-Window Trans485."""

import hashlib
import re
from pathlib import Path


FIX = 'goz-window-command-prefixes'
LIBRARY = 'goz-commands-f767'
SOURCE_SHA = '00963e306777541f1e7bf304e8ab16abc5a9115347606684f54ae7fe7892e4cc'
COMPARE_SHA = '12e3efdb4fcb2dc3538d3da018d65c486f51962e56acf8bc79d31020ab927169'
EXPECTED = (
    'EHLO!', 'GETSTS', 'GETLDP', 'GETMSG', 'RSTPRG', 'GETPRS', 'PRSTEP', 'PRGRUN', 'PRSTOP', 'GETVER', 'TMRRST',
    'GETSTB', 'SETPRG', 'PRGOTO=', 'FRCOUT=', 'STOMSK=', 'CLOMSK=', 'STOUSR=', 'CLOUSR=', 'FRCINP=',
    'STIMSK=', 'CLIMSK=', 'STIUSR=', 'CLIUSR=',
)
CALL = re.compile(r"\bTestFirstStr\((\d+),'([^']+)',arh\)")


def require_source(inputs, texts, name, expected):
    matches = [(path,text) for path,text in zip(inputs,texts) if path.name.casefold()==name.casefold()]
    if len(matches)==1:
        path,text = matches[0]
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest()==expected and raw.decode('cp1251')==text:
            return path,text
    raise ValueError(f'FIX001: {FIX} requires the exact archived {name}')


def source_edits(source):
    body = source.index('Function Trans485(byterw:char):byte;')
    declaration = source.index('  // -----------------------',body)
    classify = source.index('  case LenArh of',body)
    end = source.index('end; // case',classify)
    matches = list(CALL.finditer(source,classify,end))
    if [(int(match[1]),match[2]) for match in matches] != [(len(prefix),prefix) for prefix in EXPECTED]:
        raise ValueError(f'FIX001: {FIX} requires the original 24 prefixes in order')
    # Fit the call before the case using the original line/column widths.
    comment = '  // -----------------------'
    edits = [(declaration,declaration+len(comment),'  CmdId:Byte;'.ljust(len(comment)))]
    first_end = matches[0].end()+len(' then begin')
    first_lines = iter(('  CmdId:=', '    GozWindowCommand(@Arh[0],',
                        '    LenArh); case LenArh of', '    14:begin if CmdId=1 then begin'))

    def fit(match):
        line = next(first_lines)
        if len(line)>len(match[0]):
            raise ValueError(f'FIX001: {FIX} does not fit the measured dispatch line')
        return line.ljust(len(match[0]))

    replacement = re.sub(r'[^\r\n]+',fit,source[classify:first_end])
    assert next(first_lines,None) is None
    edits.append((classify,first_end,replacement))
    for number,match in enumerate(matches[1:],2):
        edits.append((match.start(),match.end(),f'CmdId={number}'.ljust(match.end()-match.start())))
    return edits


def plan(inputs, texts, edits, applied):
    path,source = require_source(inputs,texts,'uTranslate.mpas',SOURCE_SHA)
    require_source(inputs,texts,'uLibProc.mpas',COMPARE_SHA)
    edits.setdefault(path,[]).extend(source_edits(source))
    applied.append({'id':FIX,'version':1,'stage':'before-preprocess','source':str(path),'sha256':SOURCE_SHA,
                    'behavior':'Share 24 ordered post-CRC checks, preserving all command branches'})


def verify_build(applied, libraries, target, flags, project):
    selected = any(row['id']==FIX for row in applied)
    if selected != (LIBRARY in libraries):
        raise ValueError(f'FIX001: select {FIX} and {LIBRARY} together')
    if not selected:
        return
    if (target!='STM32F767ZI' or 'w7' not in flags or project is None or
            Path(project['path']).name.casefold()!='gozwindow.mppar' or len(project['sources'])!=25 or
            project['excludedUnits'] or project['additionalSources']):
        raise ValueError(f'FIX001: {FIX} requires the complete STM32F767ZI GOZ-Window W7 project')
