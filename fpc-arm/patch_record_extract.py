"""Conservative FPC 3.2.2 ARM peephole guards (GPL-2.0-or-later)."""
from pathlib import Path
ROOT=Path(__file__).resolve().parent

def patch_source(text):
    # These rules discard the first instruction. Its optional ROR operand must
    # never be discarded: UXTH(x ROR 16) selects a different halfword.
    rules=[('Peephole UxtbStrb2Strb done','if MatchInstruction(p, taicpu(p).opcode, [C_None], [PF_None]) and'),
           ('Peephole UXTHStrh2Strh done','if MatchInstruction(p, taicpu(p).opcode, [C_None], [PF_None]) and'),
           ('Peephole UxthUxth2Uxth done','else if MatchInstruction(p, A_UXTH, [C_None], [PF_None]) and'),
           ('Peephole UxthAndImm2Uxth done','else if MatchInstruction(p, A_UXTH, [C_None], [PF_None]) and')]
    for label,needle in rules:
        assert text.count("DebugMsg('"+label+"'")==1,label
        end=text.index("DebugMsg('"+label+"'")
        start=text.rfind(needle,0,end);assert start>=0,label
        suffix='\n                      { Preserve optional rotation when deleting UXTx. }\n                      (taicpu(p).ops=2) and'
        position=start+len(needle)
        if not text[position:].startswith(suffix):text=text[:position]+suffix+text[position:]
    return text

def main():
    path=ROOT/'source/compiler/arm/aoptcpu.pas'
    source=path.read_text();updated=patch_source(source)
    assert patch_source(updated)==updated
    if source!=updated:path.write_text(updated)
    print('ARM UXTB/UXTH peephole rules now require unrotated source instructions.')
if __name__=='__main__':main()
