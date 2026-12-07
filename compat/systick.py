"""Bounded F401 SysTick lowering, selected explicitly; no generic SFR/RAM alias."""
REGISTERS={'stk_ctrl':('Ctrl',7),'stk_load':('Load',0xffffff),'stk_val':('Val',0xffffff)}
FIELDS={'enable':0,'tickint':1,'clksource':2,'countflag':16,'b0':0,'b1':1,'b2':2,'b16':16,'0':0,'1':1,'2':2,'16':16}
ALIASES={'enable_bit':0,'tickint_bit':1,'clksource_bit':2,'countflag_bit':16}
HELPERS={'apcsystickread'+name.lower() for name,_ in REGISTERS.values()}|{'apcsystickwrite'+name.lower() for name,_ in REGISTERS.values()}|{'apcsystickreadfield','apcsystickwritefield'}
OWNED=set(REGISTERS)|set(ALIASES)|HELPERS

def lower_systick(tokens,path,libraries):
    if 'systick-f401' not in libraries:return [],set()
    from .frontend import CompatibilityError
    keys=[t.text.lower() for t in tokens];edits=[];covered=set();i=0
    def fail(i,message):raise CompatibilityError(path,tokens[i],'MP024',message)
    while i<len(tokens):
        key=keys[i]
        if key not in REGISTERS and key not in ALIASES:i+=1;continue
        start=i;end=i+1;bit=ALIASES.get(key)
        if i and keys[i-1] in ('.','@','^'):fail(i,'Qualified/addressed SysTick registers are not supported')
        if end<len(keys) and keys[end]=='.':
            if key!='stk_ctrl' or end+1>=len(keys) or keys[end+1] not in FIELDS:
                fail(i,'Only ENABLE/TICKINT/CLKSOURCE/COUNTFLAG fields of STK_CTRL are supported')
            bit=FIELDS[keys[end+1]];end+=2
        suffix,maximum=REGISTERS.get(key,('Ctrl',7))
        if keys[end:end+1]==[':=']:
            if bit==16:fail(i,'SysTick COUNTFLAG is read-only')
            value=end+1
            if value>=len(keys) or tokens[value].kind not in ('number','hex') or keys[value+1:value+2] not in ([';'],['end'],['else']):
                fail(i,'SysTick writes currently require a single unsigned integer literal')
            literal=keys[value]
            try:number=int(literal[1:],16) if literal.startswith('$') else int(literal,16 if literal.startswith('0x') else 10)
            except ValueError:fail(value,'SysTick write requires an integer literal')
            if not 0<=number<=(1 if bit is not None else maximum):
                fail(value,'SysTick value sets reserved bits or exceeds the supported field range')
            code=f'APCSysTickWriteField({bit}, {number})' if bit is not None else f'APCSysTickWrite{suffix}(${number:X})'
            edits.append((tokens[start].start,tokens[value].end,code));covered.update(t.start for t in tokens[start:value+1]);i=value+1
        else:
            if not i or keys[i-1]!=':=' or keys[end:end+1] not in ([';'],['end'],['else']):
                fail(i,'SysTick reads currently require a direct assignment; calls/VAR/addressing/compound expressions are not verified')
            code=f'APCSysTickReadField({bit})' if bit is not None else f'APCSysTickRead{suffix}'
            edits.append((tokens[start].start,tokens[end-1].end,code));covered.update(t.start for t in tokens[start:end]);i=end
    return edits,covered
