"""Preserve operand side effects in the Thumb remainder lowering."""
from pathlib import Path


ROOT = Path(__file__).resolve().parent
ORIGINAL = """      nadd,pass_1,symdef;"""
REPLACEMENT = """      nadd,nutils,pass_1,symdef;"""
START = """    function tarmmoddivnode.first_moddivint: tnode;"""
ANCHOR = """        {We can handle all cases of constant division}
        if not(cs_check_overflow in current_settings.localswitches) and"""
PATCH = """        { The inlined MOD trees below can duplicate operands. Keep the helper
          call for expressions with side effects so each operand is evaluated once. }
        if (nodetype=modn) and
           (might_have_sideeffects(left) or might_have_sideeffects(right)) then
          exit(inherited first_moddivint);
        {We can handle all cases of constant division}
        if not(cs_check_overflow in current_settings.localswitches) and"""


def main():
    path = ROOT/'source/compiler/arm/narmmat.pas'
    original = path.read_bytes()
    newline = b'\r\n' if b'\r\n' in original else b'\n'
    code = path.read_text(encoding='ascii')
    assert code.count(START) == 1
    assert code.count(ORIGINAL)+code.count(REPLACEMENT) == 1
    assert code.count(ANCHOR) == 1
    if PATCH not in code:
        code = code.replace(ORIGINAL, REPLACEMENT).replace(ANCHOR, PATCH)
        path.write_bytes(code.encode('ascii').replace(b'\n', newline))


if __name__ == '__main__':
    main()
