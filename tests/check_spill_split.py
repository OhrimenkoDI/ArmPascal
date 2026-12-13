"""D193. Differential check of live integers across two long straight blocks and a branch."""
from spill_comparison import compare


def source():
    ids = ['Value%02d' % i for i in range(18)]
    lines = ['program LiveSplit;', 'var Results:array[0..54] of DWord;',
             'function Mix(V:DWord):DWord;', 'begin Result:=V+11; end;',
             'procedure Compute(Seed,Offset:Word);', 'var '+','.join(ids)+':Word;', 'begin']
    for i,name in enumerate(ids):
        lines.append('  %s:=Seed+%d;' % (name, i*19))
    for j in range(16):
        if j==8:
            lines.extend(['  if (Seed and 1)=1 then', '  begin'])
            for i,name in enumerate(ids):
                lines.append('    %s:=%s+%d;' % (name,name,i+1))
            lines.extend(['  end else', '  begin'])
            for i,name in enumerate(ids):
                lines.append('    %s:=%s-%d;' % (name,name,2*i+1))
            lines.append('  end;')
        for i,name in enumerate(ids):
            lines.append('  %s:=%s+Mix(Seed)+%d;' % (name,name,3*i+j))
    for i,name in enumerate(ids):
        lines.append('  Results[Offset+%d]:=%s;' % (i,name))
    lines.extend(['end;','begin','  Compute(11,0);','  Compute(312,18);','  Compute(65000,36);',
                  '  Results[54]:=$600D1340;', '  while true do;', 'end.'])
    return ('\r\n'.join(lines)+'\r\n').encode('ascii')


def oracle():
    return [(17*seed + 67*i + 296 + (i+1 if seed&1 else -2*i-1)) & 65535
            for seed in (11,312,65000) for i in range(18)]


if __name__ == '__main__':
    compare(__file__, __doc__, 'split', source, oracle, 'LiveSplit', 288, 864, require_gain=True)
