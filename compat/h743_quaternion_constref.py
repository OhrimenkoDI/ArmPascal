"""Use a read-only reference ABI for the audited quaternion library arguments."""

from hashlib import sha256


FIX = 'h743-quaternion-constref'
UNIT = 'uquaternion'
DIGEST = '22954e7a1c0679a98013539b57cae93e3a1c0802d0d8a56cd0f2768803e737ae'
HEADER = 'function quatmultiply ( var a , b : tquaternion ) : tquaternion ;'.split()


def fail(reason):
    raise ValueError(f'FIX001: {FIX} {reason}')


def plan(inputs, sources, edits, applied):
    from .frontend import tokenize

    owners = [path for path in inputs if path.stem.casefold() == UNIT]
    if len(owners) != 1 or sha256(owners[0].read_bytes()).hexdigest() != DIGEST:
        fail('requires the audited, unchanged uQuaternion source')
    owner, = owners
    replacements = None
    for path, source in zip(inputs, sources):
        tokens = [token for token in tokenize(source, str(path)) if token.kind not in ('comment', 'space')]
        keys = [token.text.casefold() for token in tokens]
        for index, key in enumerate(keys):
            if key == 'quatmultiply' and (keys[index+1:index+2] != ['('] or keys[index-1:index] == ['@']):
                fail(f'cannot change the signature of a first-class routine reference in {path.name}')
        if path != owner:
            continue
        heads = [index for index in range(len(keys)) if keys[index:index+len(HEADER)] == HEADER]
        if len(heads) != 2 or not heads[0] < keys.index('implementation') < heads[1]:
            fail('requires one interface and one implementation declaration')
        replacements = [(tokens[index+3].start, tokens[index+3].end, 'constref') for index in heads]

    edits.setdefault(owner, []).extend(replacements)
    applied.append({'id': FIX, 'version': 1, 'source': str(owner), 'sha256': DIGEST,
                    'stage': 'frontend',
                    'behavior': 'Keep record arguments by reference and accept typed constants for the audited read-only routine'})
