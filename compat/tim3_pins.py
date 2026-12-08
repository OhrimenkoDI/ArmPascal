"""Lower TIM3 clock enable and the named F401 alternate-function calls."""

LIBRARY = 'tim3-pins-f401'
CLOCK = 'rcc_apb1enr'
ALT = 'gpio_alternate_function_enable'
PINS = {'_gpio_module_tim3_ch1_pa6': 1, '_gpio_module_tim3_ch2_pa7': 2,
        '_gpio_module_tim3_ch3_pb0': 3}
HELPERS = {'apcenabletimer3clock', 'apcconfiguretimer3pin'}
OWNED = {CLOCK} | set(PINS) | HELPERS
END_STATEMENT = {';', 'end', 'else', 'until'}


def lower_tim3_pins(tokens, path, libraries):
    if LIBRARY not in libraries:
        return []
    from .frontend import CompatibilityError

    keys = [token.text.lower() for token in tokens]
    edits, configured = [], set()
    for i, name in enumerate(keys):
        qualified = i > 0 and keys[i-1] in {'.', '^', '@'}
        if name == CLOCK:
            if (qualified or keys[i+1:i+5] != ['.', 'tim3en', ':=', '1']
                    or not END_STATEMENT.intersection(keys[i+5:i+6])):
                raise CompatibilityError(path, tokens[i], 'MP034', 'Expected direct RCC_APB1ENR.TIM3EN := 1')
            replacement = 'APCEnableTimer3Clock()'
        elif name == ALT and keys[i+3:i+4] and keys[i+3] in PINS:
            if (qualified or keys[i+1:i+3] != ['(', '@'] or keys[i+4:i+5] != [')']
                    or not END_STATEMENT.intersection(keys[i+5:i+6])):
                raise CompatibilityError(path, tokens[i], 'MP034', 'Expected a direct alternate-function call with a verified TIM3 pin descriptor')
            replacement = f'APCConfigureTimer3Pin({PINS[keys[i+3]]})'
            configured.add(i+3)
        elif name in HELPERS or (name in PINS and i not in configured):
            raise CompatibilityError(path, tokens[i], 'MP034', 'Use the named TIM3 alternate-function call directly')
        else:
            continue
        edits.append((tokens[i].start, tokens[i].end, replacement))
        edits.extend((token.start, token.end, '') for token in tokens[i+1:i+5])
    return edits
