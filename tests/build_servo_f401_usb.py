"""Build the ServoEEPROM snapshot with the owned F401 USB CDC transport."""

import argparse

import apc
from compat.corpus import verify_snapshot


ROOT = apc.ROOT
SERVO = ROOT / 'legacy-snapshots/autonomy-20261206/ServoEEPROM'
WORK = ROOT / 'build/servo-f401-otg'
LIBRARIES = (
    'gpio-f401', 'nvic-f401', 'dma1-flags-f401', 'tim3-pins-f401',
    'tim3-registers-f401', 'dma1-config-f401', 'dma1-buffers-f401',
    'dma1-start-f401', 'delay-f401', 'clock-hse25-f401',
)
USB_UNITS = (
    'ArmUSBDeviceState', 'ArmUSBSetup', 'ArmUSBDescriptors', 'ArmUSBEP0',
    'ArmUSBDescriptorTransfer', 'ArmUSBStandardControl', 'ArmUSBCDCControl',
    'ArmUSBACMDevice', 'ArmUSBF401Rx', 'ArmUSBF401Core', 'uUSBOTGCDC401',
)


def build(profile):
    verify_snapshot(SERVO)
    units = [SERVO / 'uMCUConfig.mpas',
             *(ROOT / 'libraries/usb' / (name + '.mpas') for name in USB_UNITS)]
    image = apc.build(
        SERVO / 'ServoEEPROM.mppar', units, WORK / profile, profile,
        libraries=LIBRARIES, fixes=('servo-flash-addresses',),
        exclude_units=('uUSBOTGCDC401.mpas',),
    )
    verify_snapshot(SERVO)
    return image


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', choices=('debug', 'release'), default='release')
    build(parser.parse_args().profile)


if __name__ == '__main__':
    main()
