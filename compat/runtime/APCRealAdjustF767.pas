unit APCRealAdjustF767;
{$mode objfpc}{$H-}

interface

function LegacyF32Adjustment(Delta, Divisor: System.Single; var Value: System.LongInt;
                            Subtract: System.Boolean): System.LongInt;

implementation

function LegacyF32Adjustment(Delta, Divisor: System.Single; var Value: System.LongInt;
                            Subtract: System.Boolean): System.LongInt; assembler; nostackframe;
asm
  vmov s1, r0
  vmov s0, r1
  vdiv.f32 s1, s1, s0
  vldr s0, [r2]
  vcvt.f32.s32 s0, s0
  cbz r3, .LAdjustAdd
  vsub.f32 s0, s0, s1
  b .LAdjustFinish
.LAdjustAdd:
  vadd.f32 s0, s0, s1
.LAdjustFinish:
  vcvtr.s32.f32 s0, s0
  vmov r0, s0
end;

end.
