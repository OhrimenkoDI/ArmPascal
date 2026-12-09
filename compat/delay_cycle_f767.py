"""Re-emit the pinned HAL Delay_Cycle Thumb loop on STM32F767ZI."""

FIX = 'goz-window-delay-cycle'
TARGET = 'STM32F767ZI'
HEADER = 'procedure delay_cycle ( cycle : dword ) ;'.split()
ORIGINAL = ('begin asm lsr r0 , # 2 ; cmp r0 , # 0 ; beq _end ; '
            '_loop : subs r0 , # 1 ; nop ; bne _loop ; _end : end ; end ;').split()
ASSEMBLY = """assembler; nostackframe;
asm
  lsr.w r0, r0, #2
  cmp r0, #0
  beq .LCycleDelayDone
.LCycleDelayLoop:
  subs r0, r0, #1
  nop
  bne .LCycleDelayLoop
.LCycleDelayDone:
end;"""


def fail(message):
    raise ValueError(f'FIX001: {FIX} {message}')


def verified_body(keys):
    if keys[:3] != ['unit','hal_stm32f7xx',';'] or 'implementation' not in keys:
        fail('requires a verified HAL_STM32F7xx unit')
    interface_end = keys.index('implementation')
    starts = [i-1 for i,key in enumerate(keys) if key == 'delay_cycle' and keys[i-1] == 'procedure']
    if len(starts) != 2 or not starts[0] < interface_end < starts[1]:
        fail('requires one interface and one implementation of Delay_Cycle')
    if any(keys[i:i+len(HEADER)] != HEADER for i in starts):
        fail('requires Delay_Cycle(Cycle:DWord)')
    first = starts[1]+len(HEADER)
    last = first+len(ORIGINAL)
    if keys[first:last] != ORIGINAL:
        fail('requires the proven Delay_Cycle counter and NOP loop')
    return first,last


def verify_project(inputs, source_texts, applied, target):
    selected = next((row for row in applied if row['id'] == FIX),None)
    if selected is None:
        return None
    if target != TARGET:
        fail(f'requires {TARGET}')

    from .frontend import tokenize
    source_path = selected['source']
    source, = (text for path,text in zip(inputs,source_texts) if str(path) == source_path)
    keys = [token.text.lower() for token in tokenize(source,source_path) if token.kind not in ('comment','space')]
    verified_body(keys)
    return source_path


def lower(tokens, selected, target):
    if not selected:
        return [], set(), set()
    if target != TARGET:
        fail(f'requires {TARGET}')
    first,last = verified_body([token.text.lower() for token in tokens])
    start,stop = tokens[first].start,tokens[last-1].end
    immediates = {token.start for token in tokens[first:last] if token.text == '#'}
    return [(start,stop,ASSEMBLY)], {tokens[first+1].start}, immediates
