"""Small, reproducible FPC 3.2.2 target addition; compiler changes are GPL-2.0-or-later."""
from pathlib import Path
ROOT=Path(__file__).resolve().parent
p=ROOT/'source/compiler/arm/cpuinfo.pas'
s=p.read_text()
if 'ct_stm32g030f6' not in s:
    s=s.replace('      ct_stm32f030c6,','      ct_stm32g030f6,\n      ct_stm32f030c6,',1)
    entry="      (controllertypestr:'STM32G030F6'; controllerunitstr:'STM32G030'; cputype:cpu_armv6m; fputype:fpu_soft; flashbase:$08000000; flashsize:$00008000; srambase:$20000000; sramsize:$00002000),\n"
    s=s.replace('      { STM32F0 series }',entry+'\n      { STM32F0 series }',1)
    p.write_text(s)
p=ROOT/'source/compiler/systems/t_embed.pas'
s=p.read_text()
if 'ct_stm32g030f6' not in s:
    s=s.replace('      ct_stm32f030c6,','      ct_stm32g030f6,\n      ct_stm32f030c6,',1)
    p.write_text(s)
print('STM32G030F6 target registered (ARMv6-M, Flash 32 KB, SRAM 8 KB).')
p=ROOT/'source/compiler/hlcgobj.pas'
s=p.read_text()
needle='      new_section(list,sec_code,wrappername,target_info.alignment.procalign);'
fix=needle+"\n{$ifdef arm}\n      { External wrappers must carry a Thumb function symbol for GNU ld. }\n      if GenerateThumbCode or GenerateThumb2Code then\n        list.concat(tai_directive.Create(asd_thumb_func,''));\n{$endif arm}"
if 'External wrappers must carry a Thumb function symbol' not in s:
    assert s.count(needle) == 1
    p.write_text(s.replace(needle,fix,1))
print('ARM external-wrapper Thumb symbol fix applied.')
