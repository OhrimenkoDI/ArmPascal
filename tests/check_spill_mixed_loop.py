"""D193. Differential check of integer spills with live values across a backedge."""
from spill_comparison import compare


def source():
    ids = ['Value%02d' % i for i in range(18)]
    lines = ['program LiveLoop;', 'var Results:array[0..54] of DWord;',
             'function Mix(V,D:DWord):DWord;', 'begin Result:=(V xor D)+7; end;',
             'procedure Compute(Seed,Offset:Word);', 'var Step:Word;']
    for i, kind in enumerate(('Byte','Word','DWord')):
        lines.append('    '+','.join(ids[i::3])+':'+kind+';')
    lines.append('begin')
    for i, name in enumerate(ids):
        lines.append('  %s:=Seed+%d;' % (name, i*23))
    lines.extend(['  for Step:=1 to 5 do','  begin'])
    for j in range(8):
        for i, name in enumerate(ids):
            other = ids[(i+7)%18]
            if j in (2,6) and i%3==j%3:
                lines.extend(['    if ((%s+Step) and 1)=0 then' % other,
                              '      %s:=Mix(%s,Step+%d)' % (name,name,j*41+i),
                              '    else',
                              '      %s:=Mix(%s,Step+%d);' % (name,name,j*17+i)])
            else:
                lines.append('    %s:=Mix(%s,Step+%d)+%s;' % (name,name,j*29+i,other))
    lines.append('  end;')
    for i,name in enumerate(ids):
        lines.append('  Results[Offset+%d]:=%s;' % (i,name))
    lines.extend(['end;','begin','  Compute(11,0);','  Compute(312,18);','  Compute(65000,36);',
                  '  Results[54]:=$600D1340;', '  while true do;', 'end.'])
    return ('\r\n'.join(lines)+'\r\n').encode('ascii')


def oracle():
    result = []
    masks = (255,65535,4294967295)*6
    branches = set()
    for seed in (11,312,65000):
        x = [(seed+i*23)&mask for i,mask in enumerate(masks)]
        for step in range(1,6):
            for j in range(8):
                for i,mask in enumerate(masks):
                    other = x[(i+7)%18]
                    if j in (2,6) and i%3==j%3:
                        odd = (other+step)&1
                        branches.add(odd)
                        delta,add = step+j*(17 if odd else 41)+i,0
                    else:
                        delta,add = step+j*29+i,other
                    x[i] = ((x[i]^delta)+7+add)&mask
        result.extend(x)
    assert branches=={0,1}
    return result


if __name__ == '__main__':
    compare(__file__, __doc__, 'mixed', source, oracle, 'LiveLoop', 156, 2160)
