"""Share the proven TCP ACK and FIN frame-building bodies for GOZ-Window."""

import hashlib
import re


FIX = 'goz-window-tcp-control'
SOURCE_SHA = 'b970e9371e4f1deddb83876e46bde060b4b0d2a5f7d24b90792e5426cd456047'
DECLARATION = 'Procedure SendTCP{mode}(var TCP_Connect: TTCP_Connect);'
PARAMETERS = {'FIN':('cTCP_Opt_Flag_Ack+cTCP_Opt_Flag_Fin','0x16d0'),
              'ACK':('cTCP_Opt_Flag_Ack','0x1000')}
WRAPPERS = (
    DECLARATION.format(mode='FIN'), 'begin',
    '  SendTCPFlags(TCP_Connect,',
    '    cTCP_Opt_Flag_Ack+cTCP_Opt_Flag_Fin, $16D0);', 'end;',
    DECLARATION.format(mode='ACK'), 'begin',
    '  SendTCPFlags(TCP_Connect, cTCP_Opt_Flag_Ack,',
    '    $1000);', 'end;',
)


def field_argument(source, start, end, field, expression, parameter):
    pattern = re.compile(rf'\btcp_header\.{field}\s*:=\s*({re.escape(expression)})\s*;')
    matches = list(pattern.finditer(source,start,end))
    if len(matches) != 1:
        raise ValueError(f'FIX001: {FIX} expects one original {field} assignment')
    first,last = matches[0].span(1)
    return first,last,parameter.ljust(last-first)


def source_edits(source):
    from .fixes import fit_fixed_width_edit
    from .frontend import tokenize

    fin,ack,rst = (source.index(DECLARATION.format(mode=mode)) for mode in ('FIN','ACK','RST'))
    if not fin<ack<rst:
        raise ValueError(f'FIX001: {FIX} requires the original adjacent acknowledge and finish builders')
    offsets = []
    bodies = []
    for mode,start,end in (('FIN',fin,ack),('ACK',ack,rst)):
        body = source.index('\nbegin',start,end)
        flags,window = PARAMETERS[mode]
        edits = [field_argument(source,body,end,'Flags',flags,'Flags'),
                 field_argument(source,body,end,'WindowSize',window,'Window')]
        rewritten = source[body:end]
        for left,right,text in reversed(edits):
            rewritten = rewritten[:left-body]+text+rewritten[right-body:]
        bodies.append([t.text.casefold() for t in tokenize(rewritten) if t.kind not in ('comment','space')])
        offsets.append(edits)
    if bodies[0]!=bodies[1]:
        raise ValueError(f'FIX001: {FIX} requires both frame bodies to differ only in TCP flags and window')
    first_local_stop = source.index('  ip4_header',fin,ack)
    header = fit_fixed_width_edit(source,fin,first_local_stop,(
        'Procedure SendTCPFlags(var TCP_Connect:TTCP_Connect', ';', 'Flags,Window:Word);',
        'var ip_header:TEther_Header;',
    ))
    wrappers = fit_fixed_width_edit(source,ack,rst,WRAPPERS)
    return [header,*offsets[0],wrappers]


def plan(inputs, texts, edits, applied):
    matches = [(path,source) for path,source in zip(inputs,texts)
               if path.name.casefold()=='drv_ethernet.mpas' and hashlib.sha256(path.read_bytes()).hexdigest()==SOURCE_SHA]
    if len(matches)!=1 or matches[0][0].read_bytes().decode('cp1251')!=matches[0][1]:
        raise ValueError(f'FIX001: {FIX} requires the exact archived GOZ-Window Ethernet driver')
    path,source = matches[0]
    edits.setdefault(path,[]).extend(source_edits(source))
    applied.append({'id':FIX,'version':1,'stage':'before-preprocess','source':str(path),'sha256':SOURCE_SHA,
                    'behavior':'Share ACK and FIN frame construction while preserving flags, window and checksums'})
