"""Run LocLog's original Win32 status receiver on captured GOZ-G2T datagrams."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import socket
import subprocess
import time
import zlib


SOURCES = {
    'types': 'uTypes.pas',
    'geometry': 'UtilUnit/uGeometry.pas',
    'track': 'Shuttle/uShuttleTrack.pas',
    'compile': 'Shuttle/uShuttleCompile.pas',
    'status': 'Shuttle/GOZ6T/uShuttleG6Tvar.pas',
    'socket': 'Shuttle/uShuttleSocket.pas',
    'form': 'Shuttle/GOZ6T/uShuttleG6TForm.pas',
    'crc': 'UtilUnit/uCRC32.pas',
}


def decode_pascal(data):
    try:
        return data.decode('utf-8-sig')
    except UnicodeDecodeError:
        return data.decode('cp1251')


def one(pattern, source):
    matches = re.findall(pattern, source, re.I | re.M | re.S)
    if len(matches) != 1:
        raise ValueError(f'Expected one source match for {pattern}, found {len(matches)}')
    return matches[0]


def record(source, name):
    return one(rf'^ *({name}\s*=\s*(?:packed\s+)?record\b.*?^ +end;)', source)


def declaration(source, name):
    return one(rf'^ *({name}\s*=[^;\n]+;)', source)


def make_probe(raw):
    source = {key: decode_pascal(data).replace('\r\n', '\n') for key, data in raw.items()}
    direction = one(r'^\s*(CosAng,SinAng\s*:\s*Real;)', record(source['geometry'], 'tAngle'))
    declarations = [declaration(source['types'], name) for name in ('DWord', 'Real')]
    declarations += [f'tAngle = record {direction} end;']
    declarations += [record(source['track'], name) for name in ('tStar', 'tLightHouseState')]
    declarations += [declaration(source['compile'], name) for name in ('tArLongint', 'tArReal', 'tarStack')]
    declarations += [record(source['compile'], name) for name in ('tCompileState', 'tProgramLines')]
    for name in ('tAKBState', 'tPosTel', 'tPosLid', 'tGLS621', 'tArStar0',
                 'tRecStarG2T', 'tEEPROMmem', 'tMainVarG6T'):
        declarations.append((declaration if name == 'tArStar0' else record)(source['status'], name))
    constants = [declaration(source['track'], 'cMaxStarFound')]
    constants += [declaration(source['compile'], name) for name in ('cMAXStackDepth', 'cParamMax')]
    nop = one(r'^(Procedure Nop; assembler;\s*asm\s+nop\s+end;)', source['types'])
    socket = one(r'^(procedure tShuttleResiveSocket\.ReadChar;.*?)^\{ tShuttleSendSocket \}', source['socket'])
    load = one(r'^(Function tShuttleG6Tvar\.UDPFromAGV\(.*?)(?=^initialization)', source['status'])
    display = []
    form = source['form'].split('procedure TShuttleG6TForm.IdleHandler', 1)[1]
    for name in ('lbMinDelay', 'lbMidDelay', 'lbDTime', 'lbStatusDrive', 'lbStateLo'):
        expression = one(rf'^\s*{name}\.Caption\s*:=\s*([^;\n]+);', form)
        if name == 'lbDTime':
            expression = 'with MainVar do Writeln(' + expression + ');'
        else:
            expression = 'Writeln(' + expression.replace('μ', 'u') + ');'
        display.append(expression)
    return '''program LocLogStatusProbe;
{$APPTYPE CONSOLE}
uses System.SysUtils, System.Classes, System.SyncObjs, uCRC32;
const
''' + '\n'.join(constants) + '\ntype\n' + '\n'.join(declarations) + '''
  tShuttle = class
    function UDPFromAGV(var Buffer: AnsiString): Boolean; virtual;
    procedure UDPForVirtual(var Buffer: AnsiString);
  end;
  tShuttleG6Tvar = class(tShuttle)
    FCSShuttle: TCriticalSection;
    FMainVar: tMainVarG6T;
    ShuttleName: string;
    LeftPack, Updates: Integer;
    NeedUpdate: Boolean;
    constructor Create;
    destructor Destroy; override;
    function UDPFromAGV(var RWBuffer: AnsiString): Boolean; override;
    procedure STSUpdate;
    procedure addExchangeLog(const MessageText: string);
  end;
  tShuttleResiveSocket = class
    FShuttle: TObject;
    BuferL, BuferBack: AnsiString;
    procedure ReadChar;
  end;

function tShuttle.UDPFromAGV(var Buffer: AnsiString): Boolean;
begin
  Result := False;
end;

procedure tShuttle.UDPForVirtual(var Buffer: AnsiString);
begin
  raise Exception.Create('Unexpected virtual message');
end;

constructor tShuttleG6Tvar.Create;
begin
  inherited;
  FCSShuttle := TCriticalSection.Create;
  ShuttleName := 'T11-G6T';
end;

destructor tShuttleG6Tvar.Destroy;
begin
  FCSShuttle.Free;
  inherited;
end;

procedure tShuttleG6Tvar.STSUpdate;
begin
  Inc(Updates);
end;

procedure tShuttleG6Tvar.addExchangeLog(const MessageText: string);
begin
  raise Exception.Create(MessageText);
end;

''' + nop + '\n\n' + socket + '\n' + load + '''
procedure PrintStatus(const MainVar: tMainVarG6T);
begin
''' + '\n'.join('  ' + expression for expression in display) + '''
  Writeln('StateHi raw: ', IntToHex(MainVar.StateHi, 8));
  Writeln('DTime ticks: ', MainVar.DTime);
  Writeln('DTime offset: ', NativeUInt(@MainVar.DTime) - NativeUInt(@MainVar));
end;

var
  I: Integer;
  Source: TFileStream;
  Shuttle: tShuttleG6Tvar;
  Receiver: tShuttleResiveSocket;
begin
  Writeln('MainVar bytes: ', SizeOf(tMainVarG6T));
  for I := 1 to ParamCount do begin
    Shuttle := tShuttleG6Tvar.Create;
    Receiver := tShuttleResiveSocket.Create;
    try
      Receiver.FShuttle := Shuttle;
      Source := TFileStream.Create(ParamStr(I), fmOpenRead);
      try
        SetLength(Receiver.BuferL, Source.Size);
        Source.ReadBuffer(Receiver.BuferL[1], Source.Size);
      finally
        Source.Free;
      end;
      if (Length(Receiver.BuferL) > 10) and (Length(Receiver.BuferL) < 1500) then
        Receiver.ReadChar;
      Writeln('File: ', ExtractFileName(ParamStr(I)));
      Writeln('Updates: ', Shuttle.Updates);
      Writeln('Wrong name: ', Shuttle.LeftPack);
      if Shuttle.NeedUpdate then PrintStatus(Shuttle.FMainVar);
    finally
      Receiver.Free;
      Shuttle.Free;
    end;
  end;
end.
'''


def seal(prefix, body):
    return prefix + body + f'{zlib.crc32(body):08X}'.encode('ascii') + b'\r'


def capture_status(source, work):
    fallback = one(r"FNextCMD := '(\$GETSTS\*[0-9A-F]{8})'", decode_pascal(source))
    fallback = fallback.encode('ascii') + b'\r'
    assert fallback == seal(b'$', b'GETSTS*')
    # The firmware's SetDateTime skips all writes if the 32-bit date is $FFFFFFFF.
    no_write = b'GETSTBFFFFFFFF' + b'00000000'*2 + b'0000FFFF' + b'00000000'*4 + b'0000*'
    requests = {'GETSTS': fallback, 'GETSTB-no-clock-write': seal(b'$', no_write) + b'\n'}
    observations = []
    remote = ('10.17.3.15', 4001)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(('10.17.3.10', 0))
        sock.connect(remote)
        sock.settimeout(2)
        for trial in range(1, 4):
            for name, request in requests.items():
                start = time.perf_counter()
                sock.send(request)
                reply, peer = sock.recvfrom(2048)
                ms = (time.perf_counter() - start) * 1000
                assert peer == remote and len(reply) == 1226 and reply.startswith(b'@STBT11-')
                assert reply[-10] == 42 and reply == seal(b'@', reply[1:-9])
                filename = f'{name}-{trial}.bin'
                (work / filename).write_bytes(reply)
                observations.append({'file': filename, 'request': name, 'peer': peer, 'bytes': len(reply),
                                     'crc32': reply[-9:-1].decode('ascii'), 'rttMs': round(ms, 2)})
            time.sleep(0.35)
    (work / 'responses.json').write_text(json.dumps(observations, indent=2) + '\n', encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('client', type=Path)
    parser.add_argument('compiler', type=Path)
    parser.add_argument('capture_dir', type=Path)
    parser.add_argument('--capture', action='store_true', help='Capture new status packets on the GOZ-G2T bench')
    args = parser.parse_args()
    work = args.capture_dir.resolve()
    work.mkdir(parents=True, exist_ok=True)
    raw = {key: (args.client / path).read_bytes() for key, path in SOURCES.items()}
    if args.capture:
        capture_status(raw['socket'], work)
    hashes = {SOURCES[key]: hashlib.sha256(data).hexdigest() for key, data in raw.items()}
    (work / 'uCRC32.pas').write_bytes(raw['crc'])
    (work / 'LocLogStatusProbe.dpr').write_bytes(make_probe(raw).replace('\n', '\r\n').encode('utf-8-sig'))
    target = args.compiler.resolve()
    library = target.parent.parent / 'lib/win32/release'
    subprocess.run([target, '-B', '-NSSystem;Winapi', '-U' + str(library), 'LocLogStatusProbe.dpr'],
                   cwd=work, check=True)
    observations = json.loads((work / 'responses.json').read_text(encoding='utf-8'))
    captures = [work / observed['file'] for observed in observations]
    payload = captures[0].read_bytes()
    wrong_crc = work / 'negative-crc.bin'
    wrong_name = work / 'negative-name.bin'
    wrong_length = work / 'negative-size.bin'

    wrong_crc.write_bytes(payload[:-9] + f'{zlib.crc32(payload[1:-9]) ^ 1:08X}'.encode('ascii') + b'\r')
    wrong_name.write_bytes(seal(b'@', b'STBX11-' + payload[8:-9]))
    wrong_length.write_bytes(seal(b'@', payload[1:8] + payload[9:-9]))
    cases = captures + [wrong_crc, wrong_name, wrong_length]
    run = subprocess.run([work / 'LocLogStatusProbe.exe', *cases], cwd=work, check=True,
                         capture_output=True, text=True, errors='replace')
    lines = run.stdout.splitlines()
    assert lines[0] == 'MainVar bytes: 1208', lines[0]
    assert [int(value) for value in re.findall(r'^Updates: (\d+)$', run.stdout, re.M)] == [1]*len(captures)+[0,0,0]
    assert [int(value) for value in re.findall(r'^Wrong name: (\d+)$', run.stdout, re.M)] == [0]*len(captures)+[0,1,0]
    ticks = [int(value) for value in re.findall(r'^DTime ticks: (\d+)$', run.stdout, re.M)]
    assert len(ticks) == len(captures) and ticks[0] < ticks[-1]
    assert raw == {key: (args.client / path).read_bytes() for key, path in SOURCES.items()}
    (work / 'model-result.json').write_text(json.dumps({'clientSources': hashes, 'output': lines,
         'cases': [p.name for p in cases], 'observations': observations}, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print(run.stdout)


if __name__ == '__main__':
    main()
