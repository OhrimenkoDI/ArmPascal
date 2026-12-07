"""Fail-closed target/vector/address guards; no hardware is accessed."""
import struct,unittest
from pathlib import Path
from unittest.mock import patch
import f401_flash_runner as runner


class FlashGuards(unittest.TestCase):
    def test_identity_accepts_verified_registers_only(self):
        value=runner.identity('0xE0042000 : 00016423\n0x1FFF7A22 : 0100')
        self.assertEqual(value['flashKiB'],256)
        for text in ('Device ID : 0x423\nFlash size: 256 KBytes',
                     '0xE0042000 : 00016431\n0x1FFF7A22 : 0100',
                     '0xE0042000 : 00016423\n0x1FFF7A22 : 0200'):
            with self.assertRaises(RuntimeError):runner.identity(text)

    def test_images_must_have_target_flash_vectors(self):
        path=runner.ROOT/'build/guard-fixture.bin'
        valid=struct.pack('<II',0x20010000,0x08000199)+bytes(504)
        for data in (b'',struct.pack('<II',0x20010000,0x20000199)+bytes(504),
                     struct.pack('<II',0x20020000,0x08000199)+bytes(504),
                     struct.pack('<II',0x20010000,0x08000198)+bytes(504)):
            with patch.object(Path,'read_bytes',return_value=data):
                with self.assertRaises(ValueError):runner.validate(path,{'_bss_end':0x20000200},0x20000080,17)
        with patch.object(Path,'read_bytes',return_value=valid):
            self.assertEqual(runner.validate(path,{'_bss_end':0x20000200},0x20000080,17),valid)
            for address,count,end in ((0x08000000,17,0x20000200),(0x200001ff,17,0x20000200),
                                      (0x20000080,0,0x20000200),(0x20000080,17,0x20010000)):
                with self.assertRaises(ValueError):runner.validate(path,{'_bss_end':end},address,count)

    def test_wrong_device_never_reaches_programming(self):
        path=runner.ROOT/'build/guard-fixture.bin'
        with patch.object(runner,'validate',return_value=b'fixture'),patch.object(runner,'call',return_value='0xE0042000 : 00016431\n0x1FFF7A22 : 0100') as call:
            with self.assertRaises(RuntimeError):runner.run(path,{},0x20000080,17,runner.ROOT/'build/guard-logs')
        self.assertEqual(call.call_count,1)
        self.assertEqual(call.call_args.args[1],'identity')

    def test_bad_read_is_preserved_and_two_good_reads_are_required(self):
        with patch.object(runner,'call'),patch.object(Path,'unlink'),patch.object(Path,'read_bytes',side_effect=[b'bad!',b'good',b'good']):
            data,attempts=runner.read_stable(runner.ROOT/'build','fixture',0x08000000,4,b'good')
        self.assertEqual(data,b'good');self.assertEqual(len(attempts),3)
        self.assertEqual([x['matchesExpected'] for x in attempts],[False,True,True])
        with patch.object(runner,'call'),patch.object(Path,'unlink'),patch.object(Path,'read_bytes',side_effect=[b'good',b'bad!',b'good',b'bad!']):
            with self.assertRaises(RuntimeError):runner.read_stable(runner.ROOT/'build','fixture',0x08000000,4,b'good')


if __name__=='__main__':unittest.main()
