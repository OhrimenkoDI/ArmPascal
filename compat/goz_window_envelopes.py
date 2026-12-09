"""Share the proven GOZ-Window hexadecimal and binary CRC envelopes."""

import hashlib
import re


FIX = 'goz-window-envelope-crc'
SOURCE_SHA = 'e19d47ba5a2c3bea9c22d24da91a32a2d377ab619447ca678ec33c731a0fbed7'
DECLARE = 'Procedure SendBufHeadCRC32{mode}(var head:string;p1 : ^byte; n : dword);'
BODY = """Procedure BuildUDPCRC(p1:^byte;n:dword;Hex:Byte;cou:Word;CRC32:DWord);
var
  i:word;
  tres : string[2];
begin
  i:=0;
  if Hex<>0 then
    while i<n do begin
      ByteToHex(p1^,tres);
      SendUDPBuf[cou] := tres[0];
      CRC32 := (CRC32 shr 8) xor Table[tres[0] xor Lo(CRC32)];
      inc(cou);
      SendUDPBuf[cou] := tres[1];
      CRC32 := (CRC32 shr 8) xor Table[tres[1] xor Lo(CRC32)];
      inc(cou);
      inc(i);
      inc(p1);
    end
  else while i<n do begin
    SendUDPBuf[cou] := p1^;
    CRC32 := (CRC32 shr 8) xor Table[p1^ xor Lo(CRC32)];
    inc(cou);
    inc(i);
    inc(p1);
  end;
  SendUDPBuf[cou]:=byte('*');
  CRC32:=(CRC32 shr 8) xor Table[byte('*') xor Lo(CRC32)];
  inc(cou);
  LongWordToHex(not CRC32,StCRC32t2);
  SendUDPBuf[cou+0] := StCRC32t2[0];
  SendUDPBuf[cou+1] := StCRC32t2[1];
  SendUDPBuf[cou+2] := StCRC32t2[2];
  SendUDPBuf[cou+3] := StCRC32t2[3];
  SendUDPBuf[cou+4] := StCRC32t2[4];
  SendUDPBuf[cou+5] := StCRC32t2[5];
  SendUDPBuf[cou+6] := StCRC32t2[6];
  SendUDPBuf[cou+7] := StCRC32t2[7];
  SendUDPBuf[cou+8] := #13;
  cou:=cou+9;
  SendBufUDPDMA(@SendUDPBuf,cou);
end;"""

WRAPPER_BODY = ("var i,cou:word; CRC32:dword;", "begin", "  cou:=1;", "  CRC32:=$FFFFFFFF;",
                "  SendUDPBuf[0]:='@';", "  i:=0;", "  while head[i] do begin", "    SendUDPBuf[cou]:=head[i];",
                "    CRC32 := (CRC32 shr 8) xor", "      Table[byte(SendUDPBuf[cou]) xor Lo(CRC32)];",
                "    inc(cou); inc(i);", "  end;")
WRAPPERS = (
    DECLARE.format(mode=''), *WRAPPER_BODY, '  BuildUDPCRC(p1,n,1,cou,CRC32);', 'end;',
    'Procedure SendBufHeadCRC32bin(', 'var head:string;p1:^byte;n:dword);',
    *WRAPPER_BODY, '  BuildUDPCRC(p1,n,0,cou,CRC32);', 'end;',
)


def fit_block(source,start,end,replacement):
    """Reflow only between tokens, retaining the archived diagnostic line widths."""
    from .fixes import fixed_width_edit
    from .frontend import tokenize

    tokens = [token for token in tokenize(replacement) if token.kind!='space']
    separators = [''] + [' ' if left.end<right.start else '' for left,right in zip(tokens,tokens[1:])]
    lines = []
    i = 0
    for old_line in re.findall(r'[^\r\n]+',source[start:end]):
        text = ''
        while i<len(tokens):
            addition = (separators[i] if text else '')+tokens[i].text
            if len(text)+len(addition)>len(old_line):
                break
            text += addition
            i += 1
        lines.append(text)
    if i!=len(tokens):
        raise ValueError(f'FIX001: {FIX} does not fit the archived frame builders')
    return fixed_width_edit(source,start,end,lines)


def source_edits(source):
    implementation = source.index('implementation')
    ascii_entry = source.index(DECLARE.format(mode=''),implementation)
    send_entry = source.index('Procedure SendBufUDPDMA(',ascii_entry)
    binary_entry = source.index(DECLARE.format(mode='bin'),send_entry)
    state_entry = source.index('Procedure SendStateB;',binary_entry)
    return [fit_block(source,ascii_entry,send_entry,BODY),
            fit_block(source,binary_entry,state_entry,'\n'.join(WRAPPERS))]


def plan(inputs,texts,edits,applied):
    matches = [(path,source) for path,source in zip(inputs,texts) if path.name.casefold()=='uetherfun.mpas']
    if len(matches)==1:
        path,source = matches[0]
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest()==SOURCE_SHA and raw.decode('cp1251')==source:
            edits.setdefault(path,[]).extend(source_edits(source))
            applied.append({'id':FIX,'version':1,'stage':'before-preprocess','source':str(path),
                            'sha256':SOURCE_SHA,'behavior':'Share CRC32 and framing while preserving both payload encodings'})
            return
    raise ValueError(f'FIX001: {FIX} requires the exact archived GOZ-Window uEtherFun unit')
