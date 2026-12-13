"""F401RC: record fields shadow independent local unsigned aliases during WITH Ptr^."""
from check_with_called_names import ROOT, explicit_fields, run

WORK=ROOT/'build/rc-1451'
CASES=('original','direct','alias','explicit')


def make_source(base,case):
    if case!='original':
        for local,field in [('SavedByte','Chosen'),('SavedHalf','ByteA'),('SavedWide','CopyHalf')]:
            base=base.replace(local,field)
    if case in ('alias','explicit'):
        base=base.replace('type\r\n','type\r\n  TSmall=Byte; THalf=Word; TWide=DWord;\r\n')
        for field,kind,alias in (('Chosen','Byte','TSmall'),('ByteA','Word','THalf'),('CopyHalf','DWord','TWide')):
            direct=f'  {field}:{kind};'
            assert base.count(direct)==1
            base=base.replace(direct,f'  {field}:{alias};')
    if case=='explicit':
        base=explicit_fields(base)
    return base.encode('ascii')


def check_generated(generated,case):
    assert ('Chosen:TSmall;' in generated)==(case in ('alias','explicit'))
    assert ('Chosen:=Second;' in generated)==(case!='original')


if __name__=='__main__':
    run(WORK,CASES,make_source,check_generated,script=__file__)
