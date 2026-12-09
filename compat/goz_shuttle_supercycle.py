"""Export the verified Shuttle callback under its legacy external name."""

from .eth_mmio_f767 import pin_sources

FIX='goz-shuttle-supercycle'
G2T_FIX='goz-g2t-supercycle'
MODULES={'g3d':'721b54af1c2a4871134c8e4cec35e6ebef724caa02344023b34b8dbcec9fb7e2',
         'usickdata':'bdf81e9181b77a94006ca5039fe0b980b19ce186d9fb95b80d6110b3b551e23a'}


G2T_MODULES={'g2t':'ad38b11b0d8dd42d329800ce52aab676f4ced17d4b256f39ba847277cb091d72',
             'usickdata':'c72e564c4d35b1d7556a39cfdeeda8d8e30f58734e26ae67984f68f4e131f905'}


def fail(reason):
    raise ValueError(f'FIX001: {FIX} {reason}')


def plan(inputs,texts,edits,*,fix=FIX):
    from .frontend import tokenize

    main='g2t' if fix==G2T_FIX else 'g3d'
    expected=G2T_MODULES if fix==G2T_FIX else MODULES
    selected=pin_sources(inputs,texts,expected,fail)
    provider=next(path for path in inputs if str(path)==selected[main])
    program=next(text for path,text in zip(inputs,texts) if path==provider)
    consumer=next(text for path,text in zip(inputs,texts) if str(path)==selected['usickdata'])
    tokens=[token for token in tokenize(program,str(provider)) if token.kind not in ('comment','space')]
    keys=[token.text.lower() for token in tokens]
    signature='procedure supercycle ( ) ;'.split()
    body='begin gettimer ( ) ; settimer ( ) ; maincycle ( ) ; translate ( ) ; mitsurealtime ( ) ; setgetinout ( ) ; setmainvar ( ) ; end ;'.split()
    if fix==G2T_FIX:
        body=('begin gettimer ( ) ; settimer ( ) ; maincycle ( ) ; translate ( ) ; '
              'setmainvar ( ) ; setgetinout ( ) ; candriverealtime ( ) ; pultrurealtime ( ) ; monitorrealtime ( ) ;').split()
    sites=[i for i in range(len(keys)) if keys[i:i+len(signature)+len(body)]==signature+body]
    imported=[token.text.lower() for token in tokenize(consumer,selected['usickdata'])
              if token.kind not in ('comment','space')]
    if len(sites)!=1 or sum(imported[i:i+len(signature)+2]==signature+['external',';']
                            for i in range(len(imported)))!=1:
        fail('requires a matching parameterless callback implementation and import')
    offset=tokens[sites[0]+len(signature)-1].end
    edits.setdefault(provider,[]).append((offset,offset," public name 'SuperCycle';"))
    return {'id':fix,'stage':'frontend','version':1,'source':str(provider),'sha256':expected[main],
            'modules':selected,'behavior':'Link the existing uSICKData callback directly to the program procedure'}
