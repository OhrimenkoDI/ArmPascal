"""Place the pinned RoketPas I2C4 buffers in linker-managed SRAM4."""

from hashlib import sha256


FIX = 'roket-i2c4-bdma-buffers'
TARGET = 'STM32H743VI'
UNIT = 'ui2c4dma'
DIGEST = '3ac7930c1683a7decd574d04518fd741b247316f63c7b5f827f793f23b1c9982'
OLD_ADDRESSES = {'i2c4dmatxbufaddr','i2c4dmarxbufaddr'}


def fail(reason):
    raise ValueError(f'FIX001: {FIX} {reason}')


def plan(inputs, sources):
    from .frontend import tokenize

    owners = [path for path in inputs if path.stem.casefold()==UNIT]
    if len(owners)!=1 or sha256(owners[0].read_bytes()).hexdigest()!=DIGEST:
        fail('requires the pinned uI2C4DMA source')
    owner, = owners
    for path, source in zip(inputs,sources):
        if path!=owner and any(token.kind=='id' and token.text.casefold() in OLD_ADDRESSES
                               for token in tokenize(source,str(path))):
            fail(f'cannot replace a numeric address exported to {path.name}')
    return {'id':FIX,'stage':'frontend','version':1,'source':str(owner),'sha256':DIGEST,
            'behavior':'Allocate two 2048-byte I2C4 BDMA buffers in linker-managed SRAM4'}


def buffer_edits(tokens):
    keys = [token.text.casefold() for token in tokens]
    edits = []

    def replace(pattern, text, count=1):
        wanted = pattern.split()
        positions = [i for i in range(len(keys)) if keys[i:i+len(wanted)]==wanted]
        if len(positions)!=count:
            fail(f'expected {count} occurrence(s) of {pattern}')
        for i in positions:
            edits.append((tokens[i].start,tokens[i+len(wanted)-1].end,text))

    for direction, address in (('tx','0x38000000'),('rx','0x38000800')):
        replace(f'i2c4dma{direction}bufaddr = {address} ;', '')

    declarations = ("I2C4BDMATxStorage: array[0..I2C4DMABufLength-1] of Byte; section '.apc.sram_d3'; "
                    "I2C4BDMARxStorage: array[0..I2C4DMABufLength-1] of Byte; section '.apc.sram_d3'; ")
    replace('i2c4dmatxbuf : ^ array [ i2c4dmabuflength ] of byte ;',
            declarations+'I2C4DMATxBuf: ^array[I2C4DMABufLength] of Byte;')
    replace('i2c4txdst := i2c4dmatxbufaddr + offset ;', 'I2C4TxDst := @I2C4BDMATxStorage[offset];')
    replace('i2c4rxsrc := i2c4dmarxbufaddr ;', 'I2C4RxSrc := @I2C4BDMARxStorage[0];')
    for direction, name, channel in (('tx','Tx',3),('rx','Rx',2)):
        replace(f'i2c4dma{direction}buf := i2c4dma{direction}bufaddr ;',
                f'I2C4DMA{name}Buf := @I2C4BDMA{name}Storage;')
        replace(f'bdma_cmar{channel} := i2c4dma{direction}bufaddr ;',
                f'BDMA_CMAR{channel} := System.PtrUInt(@I2C4BDMA{name}Storage[0]);',count=3)
    return edits


def apply_project(prepared, inputs, applied, target):
    selected = next((entry for entry in applied if entry['id']==FIX),None)
    if selected is None:
        return prepared
    if target!=TARGET:
        fail(f'requires {TARGET}')
    from .frontend import tokenize
    from .preprocessor import replace_mapped_text

    index = next(i for i, path in enumerate(inputs) if str(path)==selected['source'])
    source, mapping = prepared[index]
    tokens = [token for token in tokenize(source,selected['source']) if token.kind not in ('comment','space')]
    updated = prepared.copy()
    updated[index] = replace_mapped_text(mapping,buffer_edits(tokens))
    return updated
