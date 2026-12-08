"""Translate the supported whole-word writes and bit aliases for F401 TIM3."""

LIBRARY = 'tim3-registers-f401'
TIM3_BASE = 0x40000400
CONFIG = {'tim3_cr1': (0x00, 0), 'tim3_cr2': (0x04, 0), 'tim3_dier': (0x0C, 0),
          'tim3_ccmr1_output': (0x18, 0x6868), 'tim3_ccmr2_output': (0x1C, 0x6868),
          'tim3_ccer': (0x20, 0)}
COMPARE = {f'tim3_ccr{n}': 0x30+4*n for n in range(1, 5)}
DATA = {'tim3_cnt': 0x24, 'tim3_psc': 0x28, 'tim3_arr': 0x2C, **COMPARE}
FIELDS = {**{f'{name}_tim3_cr1_bit': (0, bit) for name, bit in
             {'cen': 0, 'udis': 1, 'urs': 2, 'dir': 4, 'arpe': 7}.items()},
          'ccds_tim3_cr2_bit': (4, 3), 'ug_tim3_egr_bit': (0x14, 0)}
for n in range(1, 5):
    FIELDS[f'cc{n}ie_tim3_dier_bit'] = (0x0C, n)
    FIELDS[f'cc{n}de_tim3_dier_bit'] = (0x0C, 8+n)
    FIELDS[f'cc{n}e_tim3_ccer_bit'] = (0x20, 4*(n-1))
PAR = dict(zip(COMPARE, ('dma1_s4par', 'dma1_s5par', 'dma1_s7par', 'dma1_s2par')))
HELPERS = {'apctim3write', 'apctim3writebit', 'apctim3writescaledcompare', 'apctim3compareaddress',
           'apctim3countervalue', 'apctim3scaledcount', 'apctim3registers', 'apctim3aliases'}
OWNED = set(CONFIG) | set(DATA) | set(FIELDS) | HELPERS
END_STATEMENT = {';', 'end', 'else', 'until'}
RUNTIME = 'MikroTIM3RegistersF401'


def small_constant(rhs):
    """Fold only the admitted integer expression when it is safe for a 16-bit register."""
    if any(token.kind == 'id' for token in rhs[::2]):
        return None
    literals = []
    for token in rhs[::2]:
        value = token.text.lower()
        number = int(value[1:], 16) if value.startswith('$') else int(value, 16 if value.startswith('0x') else 10)
        if number > 0xFFFF:
            return None
        literals.append(number)
    total, term = 0, literals[0]
    for operator, number in zip(rhs[1::2], literals[1:]):
        if operator.text == '*':
            term *= number
        else:
            total += term
            term = number if operator.text == '+' else -number
        if not (-0xFFFF <= total <= 0xFFFF and -0xFFFF <= term <= 0xFFFF):
            return None
    total += term
    return total if 0 <= total <= 0xFFFF else None


def lower_tim3_registers(tokens, path, libraries, handled=()):
    if LIBRARY not in libraries:
        return []
    from .frontend import CompatibilityError

    keys = [token.text.lower() for token in tokens]
    edits = []
    for i, name in enumerate(keys):
        if name not in OWNED or tokens[i].start in handled:
            continue

        def fail(reason):
            raise CompatibilityError(path, tokens[i], 'MP035', reason)

        before = keys[i-1:i]
        if (name in COMPARE and before == ['@'] and keys[i-3:i-1] == [PAR[name], ':=']
                and END_STATEMENT.intersection(keys[i+1:i+2])):
            address = TIM3_BASE + COMPARE[name]
            edits.extend([(tokens[i-1].start, tokens[i-1].end, ''),
                          (tokens[i].start, tokens[i].end, f'System.LongWord(${address:X})')])
            continue
        if name in HELPERS or before in (['.'], ['^'], ['@']) or keys[i+1:i+2] != [':=']:
            fail('Expected a direct supported TIM3 write or matching DMA1 PAR assignment')
        start = i+2
        end = next((j for j in range(start, len(keys)) if keys[j] in END_STATEMENT), len(keys))
        rhs = tokens[start:end]
        if not rhs or end == len(keys):
            fail('Missing or unterminated TIM3 assignment value')

        if name in FIELDS:
            register, bit = FIELDS[name]
            if len(rhs) != 1 or rhs[0].text not in ('0', '1') or (register == 0x14 and rhs[0].text != '1'):
                fail('Expected a literal 0 or 1 for a TIM3 bit, or 1 for the EGR update event')
            if register == 0x14:
                code = f'{RUNTIME}.APCTIM3Registers[{register//4}] := 1'
            else:
                code = f'{RUNTIME}.APCTIM3Aliases[{8*register+bit}] := {rhs[0].text}'
        elif name in CONFIG:
            register, expected = CONFIG[name]
            value = ''.join(keys[start:end]).replace('$', '0x').replace('%', '0b')
            count = 2 if keys[start] == '%' else 1
            try:
                literal = int(value, 0 if value.startswith(('0x', '0b')) else 10)
            except ValueError:
                literal = None
            if len(rhs) != count or literal != expected:
                fail(f'TIM3 control write requires the supported literal {expected}')
            code = f'{RUNTIME}.APCTIM3Registers[{register//4}] := {expected}'
        else:
            register = DATA[name]
            scale = len(rhs) == 3 and rhs[0].kind == 'id' and rhs[1].text == '*' and rhs[2].kind == 'real_number'
            word_cast = (len(rhs) == 6 and keys[start:start+4] == ['system', '.', 'word', '(']
                         and rhs[4].kind == 'id' and keys[end-1] == ')')
            if word_cast and name in COMPARE:
                # The explicit Pascal cast makes the value a Word before the 32-bit store.
                edits.append((tokens[i].start, tokens[i].end, f'{RUNTIME}.APCTIM3Registers[{register//4}]'))
                continue
            if scale and name in COMPARE:
                code = (f'{RUNTIME}.APCTIM3Registers[{register//4}] := '
                        f'{RUNTIME}.APCTIM3ScaledCount({rhs[0].text}, System.Single({rhs[2].text}))')
            else:
                value_tokens = rhs[::2]
                operands_ok = all(token.kind in ('id', 'number', 'hex') for token in value_tokens)
                operators_ok = all(token.text in ('*', '+', '-') for token in rhs[1::2])
                if len(rhs) % 2 == 0 or not operands_ok or not operators_ok:
                    fail('Expected a scalar integer expression or a single-precision compare product')
                constant = small_constant(rhs)
                if constant is None:
                    lhs = f'{RUNTIME}.APCTIM3Registers[{register//4}]'
                    edits.extend([(tokens[i].start, tokens[i].end, lhs),
                                  (rhs[0].start, rhs[0].start, f'{RUNTIME}.APCTIM3CounterValue('),
                                  (rhs[-1].end, rhs[-1].end, ')')])
                    continue
                code = f'{RUNTIME}.APCTIM3Registers[{register//4}] := {constant}'
        edits.append((tokens[i].start, tokens[i].end, code))
        edits.extend((token.start, token.end, '') for token in tokens[i+1:end])
    return edits
