"""Adjacent binary64 inputs for the F401 signed narrowing path, including V/2."""
import json
import math
import struct
from unittest.mock import patch

import run_f401_signed as signed
from compat.targets import get_target

WORK = signed.ROOT/'build/f401-signed-neighbors'


def inputs():
    # One ULP on either side, also near the two saturation thresholds after /2.
    magnitudes = {0, 1, (1 << 52) - 1, 1 << 52, 0x7fefffffffffffff,
                  0x7ff0000000000000, 0x7ff8000000000042}
    for center in (0.5, 1, 1.5, 2, 2**15, 2**24, 2**24+1, 2**31-1,
                   2**31, 2**31+1, 2**32-2, 2**32):
        raw, = struct.unpack('<Q', struct.pack('<d', center))
        magnitudes.update((raw-1, raw, raw+1))
    return sorted(m | sign for m in magnitudes for sign in (0, 1 << 63))


def reference(bits, divisor):
    value, = struct.unpack('<d', struct.pack('<Q', bits))
    negative = bits >> 63
    limit = 2**31 if negative else 2**31-1
    if math.isfinite(value):
        numerator, denominator = value.as_integer_ratio()
        limit = min(limit, abs(numerator) // (divisor * denominator))
    return (-limit if negative else limit) & 0xffffffff


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    suite = signed.scalar
    bits = inputs()
    expected = [reference(x, d) for x in bits for d in (1, 1, 2)]
    result = dict(hardwareTested=False, inputs=[f'{x:016x}' for x in bits],
                  expected=expected, targets={})
    for name in ('STM32F401CC', 'STM32F401RC', 'STM32F401RE'):
        with patch.object(suite, 'BITS', bits), patch.object(signed, 'SUITES', (suite,)), \
                patch.object(signed, 'TARGET', get_target(name)), patch.object(signed, 'WORK', WORK/name):
            assert signed.expected(suite) == expected
            arm = signed.check_images()[suite.NAME]
            assert arm.pop('expected') == expected
            assert len(arm['images']) == 4
            vendor = signed.reference_run()[suite.NAME]
            result['targets'][name] = dict(arm=arm, vendor=vendor)
    (WORK/'verified.json').write_text(json.dumps(result, indent=2)+'\n', encoding='ascii')
    print(len(bits), 'inputs,', len(expected)*12, 'ARM Pascal checks')
    for target in result['targets'].values():
        for row in target['vendor']['modes'].values():
            assert not row['differences'], row['differences'][:5]


if __name__ == '__main__':
    main()
