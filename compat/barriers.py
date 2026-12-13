"""Admit operand-free ARM barriers while preserving diagnostic source positions."""

from .targets import TARGETS


BARRIERS = {'dmb', 'dsb', 'isb'}
START = {'begin', ';', 'then', 'else', 'do', 'repeat'}
END = {';', 'end', 'else', 'until', '.'}


def barrier_blocks(tokens, target):
    if target not in TARGETS:
        return set()
    return lexical_barriers(tokens)


def lexical_barriers(tokens):
    # This recognizes scope boundaries only. The frontend still checks the target.
    keys = [token.text.lower() for token in tokens]
    allowed = set()
    for index, key in enumerate(keys):
        if key != 'asm' or index == 0 or keys[index-1] not in START:
            continue
        end = index+1
        while end < len(keys) and keys[end] in BARRIERS:
            if end > index+1 and tokens[end].line == tokens[end-1].line:
                break
            end += 1
        if end == index+1:
            continue
        if keys[end:end+2] == [';','end'] and tokens[end].line == tokens[end-1].line:
            end += 1
        if keys[end:end+1] == ['end'] and END.intersection(keys[end+1:end+2]):
            allowed.add(tokens[index].start)
    return allowed
