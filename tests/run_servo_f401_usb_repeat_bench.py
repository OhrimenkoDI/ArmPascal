"""Verify USB CDC, Flash append and reset on an isolated STM32F401."""
import argparse
import hashlib
import json
import re
import struct
from pathlib import Path
from unittest.mock import patch

import serial
from serial.tools import list_ports

import f401_flash_runner as cube
from run_goz_f401_flash_bench import program
from run_hardware_f401_servo_usb import diagnostics, USB_ID, usb_commands
from run_servo_flash_read import record


FLASH, FLASH_BYTES = 0x08000000, 0x40000
EEPROM_ADDRESS, EEPROM_BYTES = 0x08020000, 0x20000
SERVO_SHA = '61131e9ff510586b66e53c296adc8f989f99cb6300517156b092a01807f6d3d9'
GOZ_SHA = '2c3290f4f9f70294f3e349afde4bdeac52d8bf2a6620bcd51e5da54b8a7fe7f5'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def records(sector):
    valid, erased = [], []
    for offset in range(0,len(sector),16):
        slot = sector[offset:offset+16]
        sequence,value,_,_ = struct.unpack('<IIII',slot)
        if slot==b'\xff'*16:
            erased.append(offset)
        elif slot==record(sequence,value):
            valid.append((sequence,value))
        elif sequence==0xffffffff:
            raise RuntimeError(f'A partially programmed slot at offset {offset} would be reused')
    return valid,erased


def appended(sector,pulse):
    valid,erased=records(sector)
    sequence=max((seq for seq,_ in valid),default=0)+1
    assert 0<sequence<0xffffffff and erased
    offset=erased[0]
    value=0x56530000 | pulse
    updated=sector[:offset]+record(sequence,value)+sector[offset+16:]
    return updated,{'index':offset//16,'sequence':sequence,'pulseUsec':pulse}


def boot_pulse(sector):
    valid,_=records(sector)
    value=max(valid,default=(0,0))[1]
    return 1150 if value==0x5653073a else 1850


def command(port,text):
    with serial.Serial(port,115200,timeout=2,write_timeout=2) as stream:
        stream.reset_input_buffer()
        stream.write(text.encode('ascii')+b'\r')
        return stream.readline().decode('ascii',errors='strict').strip()


def timer_registers(log):
    ccer = re.search(r'0x40000420[ \t]*:[ \t]*([0-9a-f]{8})',log,re.I)
    counters = re.search(r'0x40000434[ \t]*:[ \t]*((?:[0-9a-f]{8}[ \t]+){3}[0-9a-f]{8})',log,re.I)
    if not ccer or not counters:
        raise RuntimeError('Missing TIM3 output register samples')
    return {'ccer':int(ccer[1],16),'ccr':[int(value,16) for value in counters[1].split()]}


def bench(probe, servo, baseline, out):
    image=servo/'ServoEEPROM.bin'
    firmware=image.read_bytes()
    greeting=baseline.read_bytes()
    metadata=json.loads((servo/'build-result.json').read_bytes())
    if (sha(firmware)!=SERVO_SHA or sha(greeting)!=GOZ_SHA or metadata['target']!='STM32F401CC'
            or metadata['profile']!='release' or metadata['sha256']!=sha(firmware)):
        raise ValueError('Expected the verified ServoEEPROM candidate and signed GozStend baseline')
    sp,entry=struct.unpack_from('<II',firmware)
    if sp!=0x20010000 or not (entry&1 and FLASH<=entry-1<FLASH+len(firmware)<EEPROM_ADDRESS):
        raise ValueError('Invalid ServoEEPROM vector table or overlap with the EEPROM sector')
    symbols={parts[2]:int(parts[0],16) for line in (servo/'ServoEEPROM.symbols.txt').read_text().splitlines()
             if len(parts:=line.split())==3}
    if any((port.vid,port.pid)==USB_ID for port in list_ports.comports()):
        raise RuntimeError('A ServoEEPROM CDC device already exists before programming')
    out.mkdir(parents=True,exist_ok=False)
    report={'status':'running','probeSerial':probe,'imageSha256':sha(firmware),'imageBytes':len(firmware),
            'baselineImageSha256':sha(greeting),'phases':{},'maximumCommandPulseUsec':1200,
            'standDisconnectedByUser':True}
    print(out,flush=True)

    def save():
        (out/'result.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')

    def confirm_sector(label, expectation):
        try:
            _,reads = cube.read_stable(out,label,EEPROM_ADDRESS,EEPROM_BYTES,expectation)
            return reads
        finally:
            cube.call(out,label+'-resume','-run')

    with patch.object(cube,'SERIAL',probe),patch.object(cube,'SWD_KHZ',1000):
        programmed=False
        try:
            report['identity']=cube.identity(cube.call(out,'identity','-r32','0xE0042000',4,'-r16','0x1FFF7A22',2))
            original,report['beforeReads']=cube.read_stable(out,'signed-original',FLASH,FLASH_BYTES)
            report['originalSha256']=sha(original)
            if original[:len(greeting)]!=greeting:
                raise RuntimeError('Live Flash differs from the verified signed GozStend')
            original_sector=original[-EEPROM_BYTES:]
            _,free=records(original_sector)
            if len(free)<4:
                raise RuntimeError('Four unused EEPROM slots are required for an append-only comparison')
            phases=report['phases']
            first_pulse=boot_pulse(original_sector)
            sector,first_slot=appended(original_sector,first_pulse)
            programmed=True
            save()
            report['programReads']=program(out,image,firmware,'program-servo-orderly')

            usb=usb_commands()
            port=usb['port']
            assert usb['replies']['servo get']==f'SERVO CH1={first_pulse} us'
            phases['coldEnumeration']={'usb':usb,'slot':first_slot,'reads':confirm_sector('first-boot',sector)}
            print(f'Cold boot enumerated {port}; {first_pulse} us saved.',flush=True)

            first=command(port,'servo 1200')
            assert first=='SERVO CH1=1200 us',first
            sector,slot=appended(sector,1200)
            phases['setPulse']={'reply':first,'slot':slot,'reads':confirm_sector('set-1200',sector)}
            save()
            print('CDC command 1200 appended a valid record.',flush=True)

            second_pulse=boot_pulse(sector)
            sector,slot=appended(sector,second_pulse)
            cube.call(out,'reset-for-second-enumeration','-rst','-run')
            again=usb_commands()
            assert again['port']==port and again['replies']['servo get']==f'SERVO CH1={second_pulse} us'
            phases['secondEnumeration']={'usb':again,'slot':slot,'reads':confirm_sector('second-boot',sector)}
            print(f'Second reset recovered {port}; {second_pulse} us boot record saved.',flush=True)

            off=command(port,'servo off')
            assert off=='SERVO CH1=OFF',off
            after=command(port,'servo get')
            assert after=='SERVO CH1=0 us',after
            sector,slot=appended(sector,0)
            phases['disableOutput']={'reply':off,'get':after,'slot':slot,'reads':confirm_sector('output-off',sector)}
            report['registers']=diagnostics(out,symbols)
            assert report['registers']['CFSR']==report['registers']['HFSR']==0
            assert report['registers']['USBFSENUMERATIONS'] and not report['registers']['USBFSRXFAULTS']
            log=cube.call(out,'servo-off-pwm-registers','-r32','0x40000420',4,'-r32','0x40000434',16)
            report['tim3AfterDisable']=timer_registers(log)
            assert not any(report['tim3AfterDisable']['ccr'])
            report['status']='passed'
            report['leftInFlash']='ServoEEPROM'
            print(f'Passed. ServoEEPROM remains on isolated F401, {port}, output off.',flush=True)
        except BaseException as error:
            report.update(status='failed',error=str(error))
            if programmed:
                try:
                    original_image=out/report['beforeReads'][-1]['file']
                    report['restoreReads']=program(out,original_image,original,'restore-signed-goz')
                    report['leftInFlash']='GozStend'
                except BaseException as recovery_error:
                    report.update(status='restore-failed',restoreError=str(recovery_error))
                    raise
            elif 'identity' in report:
                try:
                    cube.call(out,'resume-after-preflight','-run')
                except Exception as resume_error:
                    report['resumeError']=str(resume_error)
            raise
        finally:
            save()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--probe',required=True)
    parser.add_argument('--servo',required=True,type=Path)
    parser.add_argument('--baseline',required=True,type=Path)
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--execute',action='store_true',required=True)
    args=parser.parse_args()
    base=cube.ROOT/'build'
    servo,baseline,out=(path.resolve() for path in (args.servo,args.baseline,args.output))
    if (not re.fullmatch(r'[0-9A-Fa-f]{24}',args.probe)
            or not all(path.is_relative_to(base) and path!=base for path in (servo,baseline,out))):
        parser.error('Provide a 24-digit ST-Link serial and paths below build/')
    bench(args.probe.upper(),servo,baseline,out)


if __name__=='__main__':
    main()
