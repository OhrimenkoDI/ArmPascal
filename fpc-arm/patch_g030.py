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

# Core-only profiles use normal SRAM, excluding DTCM and special DMA banks.
# ST CMSIS maps F405 SRAM1/2 at 0x20000000, F767 SRAM1/2 at 0x20020000,
# and H743 AXI SRAM at 0x24000000.
targets = [
    ('stm32f767zi','STM32F767',0x200000,0x20020000,0x60000),
    ('stm32h743vi','STM32H743',0x200000,0x24000000,0x80000),
    ('stm32f405rg','STM32F405',0x100000,0x20000000,0x20000),
    ('stm32h723zg','STM32H723',0x100000,0x24000000,0x20000),
]
for name,unit,flash_size,ram_base,ram_size in targets:
    p=ROOT/'source/compiler/arm/cpuinfo.pas'
    s=p.read_text()
    if 'ct_'+name not in s:
        s=s.replace('      ct_stm32g030f6,','      ct_'+name+',\n      ct_stm32g030f6,',1)
        entry=("      (controllertypestr:'"+name.upper()+"'; controllerunitstr:'"+unit+
               "'; cputype:cpu_armv7em; fputype:fpu_soft; flashbase:$08000000; "
               f"flashsize:${flash_size:08X}; srambase:${ram_base:08X}; sramsize:${ram_size:08X}),\n")
        s=s.replace("      (controllertypestr:'STM32G030F6';",entry+"      (controllertypestr:'STM32G030F6';",1)
        p.write_text(s)
    p=ROOT/'source/compiler/systems/t_embed.pas'
    s=p.read_text()
    if 'ct_'+name not in s:
        s=s.replace('      ct_stm32g030f6,','      ct_'+name+',\n      ct_stm32g030f6,',1)
        p.write_text(s)
    print(name.upper()+' core-only profile registered (ARMv7E-M, software float).')
