"""Pin archived uLibProc call sites to the measured legacy operand types."""

import hashlib

from .h743_legacy_double import DIGEST as H743_SOURCE_SHA, TARGET as H743_TARGET
from .goz_window_strtofloat import AERO_SOURCE_SHA, G2T_SOURCE_SHA, SHUTTLE_SOURCE_SHA, SOURCE_SHA, TARGET, UNIT


ANGLE_FIX = 'goz-window-atan2'
POSITION_FIX = 'goz-window-position-char'
SHUTTLE_ANGLE_FIX = 'goz-shuttle-atan2'
SHUTTLE_POSITION_FIX = 'goz-shuttle-position-char'
G2T_ANGLE_FIX = 'goz-g2t-atan2'
G2T_POSITION_FIX = 'goz-g2t-position-char'
AERO_ANGLE_FIX = 'aero15t-atan2'
AERO_POSITION_FIX = 'aero15t-position-char'
ANGLE_FIXES = (ANGLE_FIX, SHUTTLE_ANGLE_FIX, G2T_ANGLE_FIX, AERO_ANGLE_FIX)
POSITION_FIXES = (POSITION_FIX, SHUTTLE_POSITION_FIX, G2T_POSITION_FIX, AERO_POSITION_FIX)
H743_FIX = 'h743-legacy-libproc-math'
FIXES = ANGLE_FIXES + POSITION_FIXES + (H743_FIX,)
SOURCE_PROFILES = {
    ANGLE_FIX: SOURCE_SHA, POSITION_FIX: SOURCE_SHA,
    SHUTTLE_ANGLE_FIX: SHUTTLE_SOURCE_SHA, SHUTTLE_POSITION_FIX: SHUTTLE_SOURCE_SHA,
    G2T_ANGLE_FIX: G2T_SOURCE_SHA, G2T_POSITION_FIX: G2T_SOURCE_SHA,
    AERO_ANGLE_FIX: AERO_SOURCE_SHA, AERO_POSITION_FIX: AERO_SOURCE_SHA,
    H743_FIX: H743_SOURCE_SHA,
}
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
    digest=SOURCE_PROFILES[fix]
    matches = [(path, text) for path,text in zip(inputs,texts)
               if hashlib.sha256(path.read_bytes()).hexdigest() == digest]
    if len(matches) != 1 or matches[0][0].read_bytes().decode('cp1251') != matches[0][1]:
        raise ValueError(f'FIX001: {fix} requires one unchanged uLibProc, SHA-256 {digest}')
    path, source = matches[0]
    behavior = 'Preserve the binary32 ArcTan2 result and argument order'
    if fix in POSITION_FIXES or fix == H743_FIX:
        from .frontend import tokenize
        tokens = [t for t in tokenize(source) if t.kind not in ('comment','space')]
        body = _body(tokens, POSITION_HEADER, POSITION_BODY, fix)
        character = next(t for t in body if t.text.lower() == 'ch')
        edits.setdefault(path, []).append((character.start, character.end, 'System.Ord(ch)'))
        behavior = 'Compare the string byte to the code of the Char argument'
        if fix == H743_FIX:
            _body(tokens, ANGLE_HEADER, ANGLE_BODY, fix)
            behavior = 'Bind binary32 atan2 and compare string bytes by character code'
    applied.append({'id':fix,'version':1,'stage':'frontend','source':str(path),
                    'sha256':digest,'behavior':behavior})


def source_for_target(applied, target, fpu):
    row = next((row for row in applied if row['id'] in ANGLE_FIXES or row['id'] == H743_FIX),None)
    if row is None:
        return None
    required_target = H743_TARGET if row['id'] == H743_FIX else TARGET
    if target != required_target or fpu != 'VFPV3_D16':
        raise ValueError(f"FIX001: {row['id']} requires {required_target} with its hardware FPU")
    return row['source']


def lower_angle(tokens, enabled):
    if not enabled:
        return []
    body = _body(tokens, ANGLE_HEADER, ANGLE_BODY, ANGLE_FIX)
    first, last = body[3], body[8]
    return [(first.start, last.end, f'{UNIT}.VectorAngle(Dy, Dx)')]
