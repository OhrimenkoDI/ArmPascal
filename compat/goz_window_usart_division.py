"""Use the five measured unsigned divisions in the pinned GOZ-Window HAL USART."""

import hashlib

from .frontend import tokenize


FIX = 'goz-window-usart-division'
SOURCE_SHA256 = '73e9c2a117cfaf74a231ecead46694e882e5f136546b45c03eea8a463d013588'
SIGNATURE = 'procedure usart_init ( usart_base : dword ; var usart_type : tusart_inittypedef ) ;'.split()
BLOCK = (
    'case ( reg and usart_cr1_over8 ) <> 0 of '
    'true : intdiv := ( ( 25 * apbclock ) / ( 2 * usart_type . usart_baudrate ) ) ; '
    'false : intdiv := ( ( 25 * apbclock ) / ( 4 * usart_type . usart_baudrate ) ) ; '
    'end ; tmpreg := ( intdiv / 100 ) shl 4 ; '
    'fradiv := intdiv - ( 100 * ( tmpreg shr 4 ) ) ; '
    'case ( reg and usart_cr1_over8 ) <> 0 of '
    'true : tmpreg := tmpreg or ( ( ( ( fradiv * 8 ) + 50 ) / 100 ) ) and ( 0x07 ) ; '
    'false : tmpreg := tmpreg or ( ( ( ( fradiv * 16 ) + 50 ) / 100 ) ) and ( 0x0f ) ; '
    'end ; preg := usart_base + 0x08 ; preg ^ := tmpreg ; end ;'
).split()
WINDOWS = ((' / ', 'div'), (' / ', 'div'),
           (' (IntDiv / 100) shl', '(IntDiv div 100)shl'),
           (' + 50) / 100', ' +50)div 100'), (' + 50) / 100', ' +50)div 100'))


def significant(source):
    return [token for token in tokenize(source) if token.kind not in ('comment', 'space')]


def source_edits(source):
    tokens = significant(source)
    keys = [token.text.lower() for token in tokens]
    declarations = [i for i in range(len(keys)) if keys[i:i+len(SIGNATURE)] == SIGNATURE]
    if (keys[:3] != ['unit','hal_stm32f7xx',';'] or len(declarations) != 2
            or 'implementation' not in keys[declarations[0]:declarations[-1]]):
        raise ValueError(f'FIX001: {FIX} requires the original HAL USART_Init declaration and body')
    body = declarations[1] + len(SIGNATURE)
    end = next((i for i in range(body, len(keys)) if keys[i] in ('procedure','function')), len(keys))
    start = end - len(BLOCK)
    if start <= body or keys[end:end+2] != ['procedure','usart_dmacmd'] or keys[start:end] != BLOCK:
        raise ValueError(f'FIX001: {FIX} requires the original five USART BRR divisions')
    positions = [tokens[i].start for i in range(start, end) if keys[i] == '/']
    result = []
    for position, (original, normalized) in zip(positions, WINDOWS, strict=True):
        first = position - original.index('/')
        last = first + len(original)
        if source[first:last] != original or len(original) != len(normalized):
            raise ValueError(f'FIX001: {FIX} found unexpected USART BRR spacing')
        result.append((first, last, normalized))
    first, last = tokens[start].start, tokens[end-1].end
    block = source[first:last]
    for begin, stop, value in reversed(result):
        block = block[:begin-first] + value + block[stop-first:]
    if [token.text.lower() for token in significant(block)] != ['div' if key == '/' else key for key in BLOCK]:
        raise ValueError(f'FIX001: {FIX} failed to preserve the USART BRR tokens')
    return result


def plan(inputs, source_texts, edits, applied):
    matches = [(path, source) for path, source in zip(inputs, source_texts)
               if hashlib.sha256(path.read_bytes()).hexdigest() == SOURCE_SHA256]
    if len(matches) != 1:
        raise ValueError(f'FIX001: {FIX} requires one unchanged HAL_STM32F7xx source, SHA-256 {SOURCE_SHA256}')
    path, source = matches[0]
    if path.read_bytes().decode('cp1251') != source:
        raise ValueError(f'FIX001: Source changed while planning {FIX}')
    edits.setdefault(path, []).extend(source_edits(source))
    applied.append({'id':FIX, 'version':1, 'source':str(path), 'sha256':SOURCE_SHA256,
                    'stage':'before-preprocess',
                    'behavior':'Use unsigned integer division for the five USART BRR expressions'})
