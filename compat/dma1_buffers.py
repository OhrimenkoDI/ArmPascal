"""Bind F401 TIM3 DMA1 streams to module-level arrays of Word."""

from .callback_project import Module
from .capacities import CapacityConstants
from .dma1_config import END, STREAMS
from .ram_scopes import ScalarScopes


LIBRARY = 'dma1-buffers-f401'
ADDRESS = {f'dma1_s{stream}m0ar': stream for stream in STREAMS}
COUNT = {f'dma1_s{stream}ndtr' for stream in STREAMS}
HELPERS = {'apcprogramdma1words', 'apcvaliddma1wordrange'}
OWNED = set(ADDRESS) | COUNT | HELPERS


def array_declarations(tokens, keys, constants):
    descriptors = {}
    for i in range(2, len(keys)-4):
        if keys[i:i+2] != ['array', '['] or keys[i-1] not in {'=', ':'}:
            continue
        end = next((j for j in range(i+2, len(keys)) if keys[j] in {']', ';'}), len(keys))
        if keys[end:end+4] != [']', 'of', 'word', ';']:
            continue
        try:
            dots = keys.index('..', i+2, end)
            if constants.expression(i+2, dots) != 0:
                continue
            words = constants.expression(dots+1, end)+1
        except ValueError:
            continue
        alias = keys[i-2] if keys[i-1] == '=' and tokens[i-2].kind == 'id' else None
        descriptors[i] = (alias, words)
    return descriptors


def lower_dma1_buffers(tokens, path, libraries, target):
    if LIBRARY not in libraries:
        return [], [], {}
    from .frontend import CompatibilityError

    keys = [token.text.lower() for token in tokens]
    occurrences = [i for i, key in enumerate(keys) if key in OWNED]
    if not occurrences:
        return [], [], {}

    def fail(i, reason):
        raise CompatibilityError(path, tokens[i], 'MP037', reason)

    constants = CapacityConstants(tokens)
    descriptors = array_declarations(tokens, keys, constants)
    scopes = ScalarScopes(Module(tokens, path), {}, fail)
    aliases = {}
    for i, (name, words) in descriptors.items():
        if name is None or scopes.owners[i] != 0:
            continue
        matches = scopes.names.get(name, ())
        if len(matches) == 1 and matches[0].declaration == i-2:
            aliases[name] = words

    # A module can have independent clients of one PAR. A second client
    # requires a fresh, unconditional TIM3 address immediately before M0AR.
    # This proves the selected address, not exclusion of concurrent callers.
    from .dma1_config import I2C1_PAR
    from .tim3_registers import PAR
    timer_dest = {par: compare for compare, par in PAR.items()}
    shared = {I2C1_PAR[key] for j, key in enumerate(keys)
              if key in I2C1_PAR and key in timer_dest and keys[j+1:j+4] == [':=', '@', 'i2c1_dr']}
    edits, bindings, covered, tx = [], [], set(), {}
    for i in occurrences:
        if i in covered:
            continue
        name = keys[i]
        if name not in ADDRESS:
            fail(i, 'DMA1 M0AR and NDTR must form one consecutive binding')
        stream = ADDRESS[name]
        count = f'dma1_s{stream}ndtr'
        par = f'dma1_s{stream}par'
        if stream in shared:
            prefix = keys[i-5:i] if i >= 6 else []
            if prefix == [par, ':=', '@', 'i2c1_dr', ';']:
                if 'i2c1-f401' in libraries:
                    if stream != 7 or keys[i+2:i+3] == ['@']:
                        fail(i, f'DMA1 stream {stream} PAR selects I2C1_DR. '
                                f'The TIM3 Word buffer requires {timer_dest[par].upper()}')
                    from .f401_i2c_dma import checked_tx
                    tx[i-5] = checked_tx(scopes, i, target, fail)
                    edits.extend((t.start, t.end, '') for t in tokens[i:i+7])
                # Without i2c1-f401 the PAR pass rejects this group with MP036.
                covered.add(i+4)
                continue
            if 'i2c1-f401' in libraries and (prefix != [par, ':=', '@', timer_dest[par], ';']
                                             or keys[i-6] not in ('begin',';')):
                fail(i, f'DMA1 stream {stream} also names I2C1_DR. Expected an unconditional '
                        f'{par.upper()} := @{timer_dest[par].upper()} immediately before the Word buffer')
        if (i == 0 or keys[i-1] not in {';', 'begin'} or keys[i+1:i+3] != [':=', '@']
                or keys[i+4:i+10] != ['[', '0', ']', ';', count, ':=']
                or not END.intersection(keys[i+11:i+12]) or tokens[i+3].kind != 'id'):
            fail(i, 'Expected consecutive @Array[0] and same-stream transfer-count assignments')

        buffer = i+3
        candidates = scopes.names.get(keys[buffer], ())
        owner = scopes.owners[buffer]
        local = [item for item in candidates if owner and item.scope == owner]
        globals_ = [item for item in candidates if item.scope == 0 and item.declaration < buffer]
        if local or len(globals_) != 1 or globals_[0].storage != 'module':
            fail(buffer, 'DMA1 buffer must be a directly declared module-level Word array')
        colon = globals_[0].declaration+1
        while keys[colon:colon+1] == [',']:
            colon += 2
        words = None
        if keys[colon:colon+1] == [':']:
            kind = colon+1
            if kind in descriptors and descriptors[kind][0] is None:
                words = descriptors[kind][1]
            elif keys[kind+1:kind+2] == [';']:
                words = aliases.get(keys[kind])
        if words is None:
            fail(buffer, 'DMA1 buffer must have a verified zero-based array of Word type')

        try:
            transfers = constants.expression(i+10, i+11)
        except ValueError as exc:
            fail(i+10, f'DMA1 transfer count requires a static integer: {exc}')
        if not 0 < transfers <= words:
            fail(i+10, 'DMA1 halfword transfer count exceeds the static array capacity or is zero')
        symbol = tokens[buffer].text
        call = f'APCProgramDMA1Words({stream}, @{symbol}[0], System.SizeOf({symbol}), {words}, {transfers})'
        bindings.append((stream, symbol, transfers))
        edits.append((tokens[i].start, tokens[i].end, call))
        edits.extend((token.start, token.end, '') for token in tokens[i+1:i+7])
        edits.extend((token.start, token.end, '') for token in tokens[i+8:i+11])
        covered.add(i+8)
    return edits, bindings, tx
