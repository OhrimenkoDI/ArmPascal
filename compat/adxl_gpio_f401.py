"""Direct bit-band I/O for the pinned GozStend software I2C driver."""

from dataclasses import replace
import hashlib

from .gpio import gpio_profile


FIX = 'goz-adxl-direct-gpio'
SOURCE_SHA256 = 'ed2d6f475e0e6924c232f9aa69d3befca19818722ffc5dbbf83dfb471b3e5291'
TARGETS = {'STM32F401CC', 'STM32F401RC', 'STM32F401RE'}
PINS = {'sdai': ('GPIOA_IDR', 4), 'sdao': ('GPIOA_ODR', 4), 'sclo': ('GPIOA_ODR', 5)}


def plan(inputs, source_texts, applied):
    matches = []
    for path, text in zip(inputs, source_texts):
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() == SOURCE_SHA256:
            if raw.decode('cp1251') != text:
                raise ValueError(f'FIX001: Source changed while planning {FIX}')
            matches.append(path)
    if len(matches) != 1:
        raise ValueError(f'FIX001: {FIX} requires exactly one unchanged uADXL345Soft source, '
                         f'SHA-256 {SOURCE_SHA256}')
    applied.append({'id': FIX, 'version': 1, 'source': str(matches[0]), 'sha256': SOURCE_SHA256,
                    'behavior': 'Use the proven F401 PA4/PA5 bit-band addresses for software I2C'})


def source_for_target(applied, target):
    source = next((item['source'] for item in applied if item['id'] == FIX), None)
    if source is not None and target not in TARGETS:
        raise ValueError(f'FIX001: {FIX} requires STM32F401CC/RC/RE')
    return source


def bind_direct(bindings, target):
    actual = {name: (binding.register, binding.bit) for name, binding in bindings.items()}
    if target not in TARGETS or actual != PINS or any(binding.public for binding in bindings.values()):
        raise ValueError(f'FIX001: {FIX} requires the three private F401 ADXL345 pins')
    profile = gpio_profile(target)
    return {name: replace(binding, gpio_alias=profile.resolve(binding.register, binding.bit))
            for name, binding in bindings.items()}
