"""Read the H7 GPIO input registers as separate volatile words."""

REGISTERS = {'gpioa_idr', 'gpioe_idr'}


def lower_gpio_inputs(tokens, path):
    from .frontend import CompatibilityError

    keys = [token.text.casefold() for token in tokens]
    edits = []
    for i, key in enumerate(keys):
        if key not in REGISTERS or (i >= 2 and keys[i-2:i] == ['sbit','at']):
            continue
        token = tokens[i]
        if (i and keys[i-1] in ('.','@','^')) or keys[i+1:i+2] in ([':='],['.'],['[']):
            raise CompatibilityError(path, token, 'MP024', 'GPIO IDR requires a direct word read')
        call = 'MikroCompat.__APCVolatileLoad32(@MikroClockRegistersH7.' + token.text + ')'
        edits.append((token.start,token.end,call))
    return edits
