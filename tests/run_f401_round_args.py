"""F401 binary64 argument rounding near integer boundaries, including stack slots."""
from fractions import Fraction
import json
import struct
from unittest.mock import patch

import run_f401_signed as signed
from compat.targets import get_target

WORK = signed.ROOT/'build/f401-round-args'
suite = signed.arguments


def inputs():
    # For BIAS + X the tie at the integer boundary is 2**-29 around 2**24.
    # For X + 1/4 there are ties at the end of the binade immediately below 1.
    centers = (0.75, -1.25, 1, -1, 0.5, -0.5, 2**-29, -2**-29,
               -suite.BIAS, 2**31-suite.BIAS, 2**30, -2**30, 2**31-0.25, -2**31-0.25)
    for center in centers:
        raw, = struct.unpack('<Q', struct.pack('<d', center))
        yield from range(raw-2, raw+3)


def reference(bits):
    # Compute in exact fractions, round once to binary64, then truncate and saturate.
    result = []
    for i, raw in enumerate(bits):
        x = Fraction.from_float(struct.unpack('<d', struct.pack('<Q', raw))[0])
        for arg in (x, x+Fraction(1,4), 100+i, x+suite.BIAS, 2*x, x, x):
            n = int(float(arg))
            result.append(max(-2**31, min(2**31-1, n)) & 0xffffffff)
    return result


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    bits = list(inputs())
    expected = reference(bits)
    assert len(set(bits)) == len(bits) == 70 and len(expected) == 490
    result = dict(inputs=[f'{x:016x}' for x in bits], columns=suite.COLUMNS,
                  expected=expected, targets={}, hardwareTested=False)
    for name in ('STM32F401CC', 'STM32F401RC', 'STM32F401RE'):
        with patch.object(suite, 'BITS', bits), patch.object(signed, 'SUITES', (suite,)), \
                patch.object(signed, 'TARGET', get_target(name)), patch.object(signed, 'WORK', WORK/name):
            assert signed.expected(suite) == expected
            arm = signed.check_images()[suite.NAME]
            assert arm.pop('expected') == expected and len(arm['images']) == 4
            vendor = signed.reference_run()[suite.NAME]
            result['targets'][name] = dict(arm=arm, vendor=vendor)
    (WORK/'verified.json').write_text(json.dumps(result, indent=2)+'\n', encoding='ascii')
    for target in result['targets'].values():
        for row in target['vendor']['modes'].values():
            assert not row['differences'], row['differences'][:5]


if __name__ == '__main__':
    main()
