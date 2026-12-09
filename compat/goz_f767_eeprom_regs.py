"""Resolve pinned STM32F767 I2C2 DMA EEPROM units."""

from .eth_mmio_f767 import pin_sources

FIX='goz-f767-eeprom-registers'
LIBRARY='eeprom-registers-f767'
UNIT='MikroEepromRegistersF767'
TARGET='STM32F767ZI'
DIGESTS={
    'fe515b12e2bf4da915a224764a8b7639a318006dfe59138c8f2986b372d1bf84',
    '8501b3ea47eae803fc595c9891ff9592ecc26cc6b4bff0e10c1ed29c1d7fbe0c',
    'd65b4c0b4a8f01cf1371aba0d71a7d6e76764afdb43db5c07e4ad9c352097287',
}
REGISTER_ADDRESSES={'rcc_ahb1enr':0x40023830,'i2c2_cr1':0x40005800,
    'i2c2_cr2':0x40005804,'i2c2_rxdr':0x40005824,'i2c2_txdr':0x40005828,
    'dma1_lifcr':0x40026008,'dma1_hifcr':0x4002600c}
for stream,base in ((3,0x40026058),(4,0x40026070)):
    REGISTER_ADDRESSES.update({f'dma1_s{stream}{name}':base+offset for name,offset in
                               (('cr',0),('ndtr',4),('par',8),('m0ar',12),('fcr',20))})
STREAM_CR_BITS={'en':0,'tcie':4,'pfctrl':5,'dir0':6,'dir1':7,'circ':8,'pinc':9,'minc':10,
                'psize0':11,'psize1':12,'msize0':13,'msize1':14,'pl0':16,'pl1':17,
                'pburst0':21,'pburst1':22,'mburst0':23,'mburst1':24,
                'chsel0':25,'chsel1':26,'chsel2':27,'chsel3':28}
CR1_BITS={'pe':0,'txie':1,'rxie':2,'nackie':4,'stopie':5,'tcie':6,'txdmaen':14,'rxdmaen':15}
CR2_BITS={'rd_wrn':10,'13':13,'reload':24,'autoend':25,'pecbyte':26}
CLEAR_FLAGS={'ctcif3':('dma1_lifcr',27),'ctcif4':('dma1_hifcr',5)}


def fail(reason):
    raise ValueError(f'FIX001: {FIX} {reason}')


def plan(inputs,sources):
    import hashlib

    owners=[path for path in inputs if path.stem.casefold()=='ueeprom']
    if len(owners)!=1:
        fail('requires a single pinned EEPROM source')
    sha=hashlib.sha256(owners[0].read_bytes()).hexdigest()
    if sha not in DIGESTS:
        fail('requires a known EEPROM source version')
    pinned=pin_sources(inputs,sources,{'ueeprom':sha},fail)
    return {'id':FIX,'stage':'frontend','version':1,'source':pinned['ueeprom'],'sha256':sha,
            'behavior':'Bind I2C2 and DMA1 streams 3 and 4 to their verified F767 registers'}


def pascal_register(name):
    return 'APCEEPROM_'+name.upper()


def apply_project(prepared,inputs,applied,target,libraries):
    selected=next((fix for fix in applied if fix['id']==FIX),None)
    if selected is None:
        return prepared
    if target!=TARGET or LIBRARY not in libraries:
        fail(f'requires {TARGET} and {LIBRARY}')
    from .frontend import tokenize
    from .preprocessor import replace_mapped_text

    index=next(i for i,path in enumerate(inputs) if str(path)==selected['source'])
    source,mapping=prepared[index]
    tokens=[token for token in tokenize(source,selected['source']) if token.kind not in ('comment','space')]
    updated=prepared.copy()
    updated[index]=replace_mapped_text(mapping,register_edits(tokens))
    return updated


def register_edits(tokens):
    keys=[token.text.lower() for token in tokens]
    edits=[]
    bits={'rcc_ahb1enr':{'dma1en':21},'dw':CR2_BITS,
          'dma1_s3cr':STREAM_CR_BITS,'dma1_s4cr':STREAM_CR_BITS,
          'dma1_s3fcr':{'dmdis':2},'dma1_s4fcr':{'dmdis':2}}
    aliases={f'{field}_i2c2_cr1_bit':('i2c2_cr1',bit) for field,bit in CR1_BITS.items()}
    aliases.update({f'en_dma1_s{stream}cr_bit':(f'dma1_s{stream}cr',0) for stream in (3,4)})
    flags={'ctcif3_dma1_lifcr_bit':CLEAR_FLAGS['ctcif3'],
           'ctcif4_dma1_hifcr_bit':CLEAR_FLAGS['ctcif4']}
    for i,name in enumerate(keys):
        selector=keys[i+2] if keys[i+1:i+2]==['.'] and i+2<len(keys) else None
        flag=flags.get(name)
        bit=aliases.get(name)
        last=i
        use_whole=name in REGISTER_ADDRESSES
        if selector is not None and (use_whole or name=='dw'):
            last=i+2
            if name=='dma1_hifcr':
                flag=CLEAR_FLAGS.get(selector)
            if name in bits and selector in bits[name]:
                bit=name,bits[name][selector]
            if flag is None and bit is None:
                fail(f'unknown field {name}.{selector}')
        if flag is not None or bit is not None:
            reg,number=flag or bit
            value=reg if reg=='dw' else pascal_register(reg)
            mask=1<<number
            if keys[last+1:last+2]==[':=']:
                if keys[last+2] not in ('0','1') or keys[last+3] not in (';','end','else'):
                    fail(f'requires a literal register bit store for {name}')
                asserted=keys[last+2]=='1'
                if flag and not asserted:
                    fail('DMA completion clears require a one')
                if flag:
                    rhs=f'${mask:08X}'
                elif asserted:
                    rhs=f'{value} or ${mask:08X}'
                else:
                    rhs=f'{value} and System.LongWord(${0xffffffff ^ mask:08X})'
                edits.append((tokens[i].start,tokens[last+2].end,f'{value} := {rhs}'))
            elif flag is None:
                edits.append((tokens[i].start,tokens[last].end,f'({value} and ${mask:08X})'))
            else:
                fail('DMA completion clear registers may only be written')
        elif use_whole:
            if name in ('i2c2_rxdr','i2c2_txdr'):
                if keys[i-1]!='@':
                    fail('the DMA peripheral address must be taken explicitly')
                edits.append((tokens[i-1].start,tokens[i].end,f'${REGISTER_ADDRESSES[name]:08X}'))
            else:
                edits.append((tokens[i].start,tokens[i].end,pascal_register(name)))
                if name.endswith('m0ar'):
                    if keys[i+1]!=':=' or keys[i+2] not in ('@','b','buf'):
                        fail('requires a checked DMA buffer pointer')
                    end=i+3 if keys[i+2]=='@' else i+2
                    if keys[end+1]!=';':
                        fail('requires one DMA buffer pointer operand')
                    edits.extend([(tokens[i+2].start,tokens[i+2].start,'System.PtrUInt('),
                                  (tokens[end].end,tokens[end].end,')')])
    pattern='memmove ( @ eeprompage [ 0 ] , b , nn ) ;'.split()
    moves=[i for i in range(len(keys)) if keys[i:i+len(pattern)]==pattern]
    if len(moves)!=1:
        fail('requires the single EEPROM buffer copy')
    start,=moves
    edits.append((tokens[start].start,tokens[start+len(pattern)-2].end,'System.Move(b^, EEPROMPage[0], nn)'))
    return edits
