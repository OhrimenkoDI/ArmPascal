"""Pin two GOZ-Window call sites to the measured legacy operand types."""

import hashlib

from .goz_window_strtofloat import SOURCE_SHA, TARGET, UNIT


ANGLE_FIX = 'goz-window-atan2'
POSITION_FIX = 'goz-window-position-char'
ANGLE_HEADER = 'function arctan2 ( var dy , dx : real ) : real ;'.split()
ANGLE_BODY = 'begin result := atan2 ( dx , dy ) ; end ;'.split()
POSITION_HEADER = 'function position ( ch : char ; var st : string ; s , e : word ) : integer ;'.split()
POSITION_BODY = ('var i : integer ; begin result := - 1 ; for i := s to e - 1 do begin '
                 'if st [ i ] = ch then begin result := i ; exit ; end ; end ; end ;').split()


def _body(tokens, header, body, fix):
    keys = [token.text.lower() for token in tokens]
    declarations = [i for i in range(len(keys)) if keys[i:i+len(header)] == header]
    if (keys[:3] != ['unit','ulibproc',';'] or len(declarations) != 2 or
            'implementation' not in keys[declarations[0]:declarations[1]]):
        raise ValueError(f'FIX001: {fix} requires the original uLibProc declaration')
    start = declarations[1] + len(header)
    if keys[start:start+len(body)] != body:
        raise ValueError(f'FIX001: {fix} requires the original comparison and control flow')
    return tokens[start:start+len(body)]


def plan(fix, inputs, texts, edits, applied):
    matches = [(path, text) for path,text in zip(inputs,texts)
               if hashlib.sha256(path.read_bytes()).hexdigest() == SOURCE_SHA]
    if len(matches) != 1 or matches[0][0].read_bytes().decode('cp1251') != matches[0][1]:
        raise ValueError(f'FIX001: {fix} requires one unchanged uLibProc, SHA-256 {SOURCE_SHA}')
    path, source = matches[0]
    behavior = 'Preserve the binary32 ArcTan2 result and argument order'
    if fix == POSITION_FIX:
        from .frontend import tokenize
        tokens = [t for t in tokenize(source) if t.kind not in ('comment','space')]
        body = _body(tokens, POSITION_HEADER, POSITION_BODY, fix)
        character = next(t for t in body if t.text.lower() == 'ch')
        edits.setdefault(path, []).append((character.start, character.end, 'System.Ord(ch)'))
        behavior = 'Compare the string byte to the code of the Char argument'
    applied.append({'id':fix,'version':1,'stage':'frontend','source':str(path),
                    'sha256':SOURCE_SHA,'behavior':behavior})


def source_for_target(applied, target, fpu):
    source = next((row['source'] for row in applied if row['id'] == ANGLE_FIX),None)
    if source is not None and (target != TARGET or fpu != 'VFPV3_D16'):
        raise ValueError(f'FIX001: {ANGLE_FIX} requires {TARGET} with its hardware FPU')
    return source


def lower_angle(tokens, enabled):
    if not enabled:
        return []
    body = _body(tokens, ANGLE_HEADER, ANGLE_BODY, ANGLE_FIX)
    first, last = body[3], body[8]
    return [(first.start, last.end, f'{UNIT}.VectorAngle(Dy, Dx)')]
