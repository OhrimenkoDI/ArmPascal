"""Lower the pinned F767 HAL's binary32 square root to the FPC intrinsic."""

FIX = 'goz-window-sqrt-f4'
TARGET = 'STM32F767ZI'
HEADER = 'function sqrt_f4 ( f_in : real ) : real ;'.split()
ORIGINAL = ('begin r0 := @ f_in ; asm vldr . 32 s0 , [ r0 , # 0 ] '
            'vsqrt . f32 s0 , s0 end ; r0 := @ result ; '
            'asm vstr . 32 s0 , [ r0 , # 0 ] end ; end ;').split()
INTRINSIC = 'begin\n  Result:=System.Sqrt(f_in);\nend;'


def fail(message):
    raise ValueError(f'FIX001: {FIX} {message}')


def verified_body(keys, target, fpu):
    if target != TARGET:
        fail(f'requires {TARGET}')
    if fpu != 'VFPV3_D16':
        fail('requires the hardware FPU to preserve SQRT_F4 binary32 and FPSCR behavior')
    if keys[:3] != ['unit','hal_stm32f7xx',';'] or 'implementation' not in keys:
        fail('requires a verified HAL_STM32F7xx unit')
    interface_end = keys.index('implementation')
    starts = [i-1 for i,key in enumerate(keys) if key == 'sqrt_f4' and keys[i-1] == 'function']
    if len(starts) != 2 or not starts[0] < interface_end < starts[1]:
        fail('requires one interface and one implementation of SQRT_F4')
    if any(keys[i:i+len(HEADER)] != HEADER for i in starts):
        fail('requires SQRT_F4(f_in:Real):Real')
    first = starts[1]+len(HEADER)
    last = first+len(ORIGINAL)
    if keys[first:last] != ORIGINAL:
        fail('requires the proven SQRT_F4 binary32 load, square root, and store')
    return first,last


def verify_project(inputs, source_texts, applied, target, fpu):
    selected = next((row for row in applied if row['id'] == FIX),None)
    if selected is None:
        return None

    from .frontend import tokenize
    source_path = selected['source']
    source, = (text for path,text in zip(inputs,source_texts) if str(path) == source_path)
    keys = [token.text.lower() for token in tokenize(source,source_path) if token.kind not in ('comment','space')]
    verified_body(keys,target,fpu)
    return source_path


def lower(tokens, fpu, target):
    if fpu is None:
        return [], set(), set()
    first,last = verified_body([token.text.lower() for token in tokens],target,fpu)
    start,stop = tokens[first].start,tokens[last-1].end
    asm = {token.start for token in tokens[first:last] if token.text.lower() == 'asm'}
    immediates = {token.start for token in tokens[first:last] if token.text == '#'}
    return [(start,stop,INTRINSIC)],asm,immediates
