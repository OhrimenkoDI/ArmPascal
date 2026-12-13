"""Core-only F401/F767/H743 builds and target-specific startup."""
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import re
import struct

from .targets import get_target


SIZE_OPTIMIZATION_FLAGS = {
    'STM32F401RC': ('-O3', '-Os'),
    'STM32F767ZI': ('-O2', '-Os'),
}
H743_H750 = {'STM32H743VI', 'STM32H750VB'}


G2T_ORG_BOOT_UNITS = (
    'mikrogpiof767', 'mikronvicf767', 'mikroclockhse8f767',
    'mikrocan1f767', 'mikroi2c2f767', 'mikrouart2rxdmaf767',
)


def optimization_flags(target, profile, optimize_size=False):
    if profile not in ('debug', 'release'):
        raise ValueError('Unknown build profile')
    if not optimize_size:
        return ('-O-',) if profile == 'debug' else ('-O2',)
    if profile != 'release':
        raise ValueError('OPT001: --optimize-size requires --profile release')
    if target not in SIZE_OPTIMIZATION_FLAGS:
        supported = ', '.join(SIZE_OPTIMIZATION_FLAGS)
        raise ValueError(f'OPT001: --optimize-size is unavailable for {target}; supported targets: {supported}')
    return SIZE_OPTIMIZATION_FLAGS[target]


def board_sources(target, *, fixed_dtcm_record=False, fixed_uart2_rx=False, fixed_uart5_rx=False, dtcm_layout=None,
                  goz_g2t_legacy_fpscr=False, legacy_fpscr=False, sram_sections=(), h743_power_startup=False,
                  native_systick=False):
    from .startup_fpscr import startup_fpscr_bits
    fpscr_bits = startup_fpscr_bits(target.name,target.fpu,dtcm_layout,legacy_fpscr=legacy_fpscr,
                                   goz_g2t_legacy_fpscr=goz_g2t_legacy_fpscr)
    if dtcm_layout is not None and not fixed_dtcm_record:
        raise ValueError('DTCM001: A fixed DTCM layout requires a verified record')
    dtcm_startup = ''
    if fixed_dtcm_record:
        from .absolute_ram import TARGET, storage_window
        if target.name != TARGET:
            raise ValueError('MP006: Fixed DTCM record requires STM32F767ZI')
        start_address, end_address = storage_window(dtcm_layout)
        dtcm_startup = f"""  ldr r1, ={start_address:#010x}
  ldr r2, ={end_address:#010x}
6:
  str r3, [r1], #4
  cmp r1, r2
  bne 6b
"""
    if fixed_uart2_rx:
        from .uart2_rx_dma_f767 import TARGET, buffer_layout
        if target.name != TARGET:
            raise ValueError('MP044: Fixed UART2 RX DMA requires STM32F767ZI')
        uart2_start, uart2_bytes, _ = buffer_layout(dtcm_layout)
        uart2_end = uart2_start + uart2_bytes
        if fixed_dtcm_record and max(start_address,uart2_start)<min(end_address,uart2_end):
            raise ValueError('MP044: Fixed UART2 RX and DTCM storage windows overlap')
        dtcm_startup += f"""  ldr r1, ={uart2_start:#010x}
  ldr r2, ={uart2_end:#010x}
7:
  strb r3, [r1], #1
  cmp r1, r2
  bne 7b
"""
    if fixed_uart5_rx:
        from .goz_window_uart5_rx import TARGET, buffer_layout
        if target.name != TARGET:
            raise ValueError('MP045: Fixed UART5 RX DMA requires STM32F767ZI')
        uart5_start,uart5_bytes,_=buffer_layout(dtcm_layout)
        uart5_end=uart5_start+uart5_bytes
        if fixed_dtcm_record and max(start_address,uart5_start)<min(end_address,uart5_end):
            raise ValueError('MP045: Fixed UART5 RX and DTCM storage windows overlap')
        if fixed_uart2_rx and max(uart2_start, uart5_start) < min(uart2_end, uart5_end):
            raise ValueError('MP045: Fixed UART2 and UART5 RX buffers overlap')
        dtcm_startup += f"""  ldr r1, ={uart5_start:#010x}
  ldr r2, ={uart5_end:#010x}
8:
  strb r3, [r1], #1
  cmp r1, r2
  bne 8b
"""
    fpu_start = ''
    if target.fpu != 'SOFT':
        fpu_start = '''  ldr r0, =0xe000ed88
  ldr r1, [r0]
  orr r1, r1, #0x00f00000
  str r1, [r0]
  dsb
  isb
  ldr r0, =0xe000ef34
  ldr r1, [r0]
  orr r1, r1, #0x80000000
  bic r1, r1, #0x40000000
  str r1, [r0]
  dsb
  isb
'''
    if fpscr_bits:
        fpu_start += f'''.fpu vfpv3-d16
  vmrs r1, fpscr
  orr r1, r1, #{fpscr_bits:#010x}
  vmsr fpscr, r1
'''
    irq_table = f'  .rept {target.irqs}\n  .word Default_Handler\n  .endr\n'
    if target.reserved_irqs:
        irq_table = ''.join('  .word 0\n' if i in target.reserved_irqs else '  .word Default_Handler\n'
                            for i in range(target.irqs))
    power_init = ''
    if h743_power_startup:
        if target.name not in H743_H750:
            raise ValueError('H743/H750 supply startup requires an H743/H750 target')
        # Complete the power-on supply configuration while retaining the board's
        # LDO/BYPASS selection. Run without RAM until ACTVOSRDY is asserted.
        power_init = '''  ldr r0, =0x5802480c
  ldr r1, [r0]
  tst r1, #4
  beq .Lh743_wait_actvos
  bic r1, r1, #4
  str r1, [r0]
  dsb
.Lh743_wait_actvos:
  ldr r0, =0x58024804
  ldr r2, =0x100000
.Lh743_poll_actvos:
  ldr r1, [r0]
  tst r1, #0x2000
  bne .Lh743_power_ready
  subs r2, #1
  bne .Lh743_poll_actvos
  b _haltproc
.Lh743_power_ready:
'''
    axi_init = ''
    bss_init = '''  ldr r1, =_bss_start
  ldr r2, =_bss_end
  movs r3, #0
3:
  cmp r1, r2
  bcs 4f
  strb r3, [r1]
  adds r1, #1
  b 3b
4:
'''
    if target.name in H743_H750 | {'STM32H723ZG'}:
        # AXI SRAM has a 64-bit ECC granule. Touch whole doublewords before
        # copying any bytes or using the stack. The image executes from Flash.
        axi_init = f'''  ldr r0, ={target.ram_base:#010x}
  ldr r1, =_stack_top
  movs r2, #0
  movs r3, #0
.Lclear_axi_sram:
  strd r2, r3, [r0], #8
  cmp r0, r1
  bcc .Lclear_axi_sram
  dsb
'''
        bss_init = ''
    extended_ram_init = ''
    if sram_sections:
        from .ram_sections import memory_window, startup as sram_startup
        for region in sram_sections:
            memory_window(region, target.name)
        extended_ram_init = sram_startup(sram_sections)
    faults = 'Default_Handler, Default_Handler, Default_Handler' if target.arch != 'ARMV6M' else '0, 0, 0'
    debug_exception = '0' if target.arch == 'ARMV6M' else 'Default_Handler'
    systick = 'SysTick_Handler' if native_systick else 'Default_Handler'
    startup = f'''.syntax unified
.cpu {target.cpu}
.thumb
.section .init.interrupt_vectors,"a",%progbits
.balign 4
.global g_vectors
g_vectors:
  .word _stack_top, _START
  .word Default_Handler, Default_Handler, {faults}
  .word 0, 0, 0, 0
  .word Default_Handler, {debug_exception}, 0, Default_Handler, {systick}
{irq_table}.section .text.startup,"ax",%progbits
.global _START
.type _START,%function
.thumb_func
_START:
  cpsid i
{power_init}{axi_init}{extended_ram_init}  ldr r0, =_etext
  ldr r1, =_data
  ldr r2, =_edata
1:
  cmp r1, r2
  bcs 2f
  ldrb r3, [r0]
  strb r3, [r1]
  adds r0, #1
  adds r1, #1
  b 1b
2:
{bss_init}{dtcm_startup}  ldr r0, =0xe000ed08
  ldr r1, =g_vectors
  str r1, [r0]
  dsb
  isb
{fpu_start}  cpsie i
  bl PASCALMAIN
  b _haltproc
.size _START, .-_START
.ltorg
.global Default_Handler
.global _haltproc
.type Default_Handler,%function
.type _haltproc,%function
.thumb_func
Default_Handler:
.thumb_func
_haltproc:
  cpsid i
5:
  b 5b
.size _haltproc, .-_haltproc
'''
    unit = f'''unit {target.unit};
{{$mode objfpc}}{{$H-}}
interface
function Read32(Address: PtrUInt): LongWord;
procedure Write32(Address: PtrUInt; Value: LongWord);
implementation
{{$link startup.o}}
function Read32(Address: PtrUInt): LongWord; assembler; nostackframe;
asm
  ldr r0, [r0]
end;
procedure Write32(Address: PtrUInt; Value: LongWord); assembler; nostackframe;
asm
  str r1, [r0]
end;
end.
'''
    return startup, unit


def validate_image(target, data, symbols):
    if not target.vector_bytes < len(data) <= target.flash_bytes:
        raise ValueError('TARGET002: Image is empty or exceeds target Flash')
    vectors = struct.unpack('<'+str(16+target.irqs)+'I', data[:target.vector_bytes])
    if vectors[0] != target.stack_top or vectors[1] != (symbols['_START']|1):
        raise ValueError('TARGET002: Incorrect stack or reset vector')
    if any(vectors[16+index] != 0 for index in target.reserved_irqs):
        raise ValueError('TARGET002: Reserved IRQ vectors must be zero')
    if symbols.get('g_vectors') != target.flash_base:
        raise ValueError('TARGET002: Vector table is not at Flash origin')
    if any(v and (not v&1 or not target.flash_base <= v-1 < target.flash_base+len(data)) for v in vectors[1:]):
        raise ValueError('TARGET002: Invalid Thumb exception vector')
    if not target.ram_base <= symbols['_data'] <= symbols['_edata'] <= symbols['_bss_start'] <= symbols['_bss_end'] <= target.stack_top-1024:
        raise ValueError('TARGET002: Invalid RAM layout or less than 1 KB remaining for stack')


def build(cfg, profile, backend):
    target = get_target(cfg['target'])
    target = replace(target,fpu=cfg.get('fpu',target.fpu))
    if target.name == 'STM32G030F6' and cfg.get('nativeSysTick'):
        target = replace(target, reserved_irqs=(0, 7, 14, 16, 17, 19, 28, 29, 30))
    qspi_xip = cfg.get('h743QspiXip', False)
    if qspi_xip:
        if target.name not in H743_H750:
            raise ValueError('QSPI XIP layout requires STM32H743VI or STM32H750VB')
        # MiniSTM32H743 boot checks the top-of-stack address against AXI SRAM.
        target = replace(target, flash_base=0x90000000, flash_bytes=0x800000,
                         ram_bytes=target.ram_bytes-8)
    optimizer = optimization_flags(target.name, profile, cfg.get('optimizeSize', False))
    if cfg.get('interruptBindings'):
        from .interrupts import TARGETS as IRQ_TARGETS
        if target.name not in IRQ_TARGETS:
            raise ValueError('IRQ001: Interrupt bindings are not supported for this target')
    if target.name == 'STM32G030F6' and not cfg.get('nativeSysTick'):
        return backend.build(cfg,profile)
    out = Path(cfg['output']).resolve()
    root = Path(cfg['root']).resolve()
    if not out.is_relative_to(root/'build') or out == root/'build':
        raise ValueError('Target build output must be below repository/build')
    if Path(cfg['source']).resolve().is_relative_to(out):
        # apc's generated source directory is the only intentional exception.
        if not Path(cfg['source']).resolve().is_relative_to(out/'generated'):
            raise ValueError('Target input must be separate from output')
    name = cfg['name']
    if not re.fullmatch('[A-Za-z][A-Za-z0-9_]*', name):
        raise ValueError('Invalid Pascal program name')
    out.mkdir(parents=True,exist_ok=True)
    marker = out/'build-result.json'; marker.unlink(missing_ok=True)
    for suffix in ('.elf','.bin','.hex'):
        (out/(name+suffix)).unlink(missing_ok=True)
    log = out/'build.log'; log.write_text('',encoding='utf-8')
    board = out/'core-board'; board.mkdir(exist_ok=True)
    fixed_dtcm_record = cfg.get('fixedDTCMRecord', False)
    fixed_uart2_rx = cfg.get('fixedUART2RxDMABuffer',False)
    fixed_uart5_rx = cfg.get('fixedUART5RxDMABuffer',False)
    dtcm_layout = cfg.get('dtcmLayout')
    goz_g2t_legacy_fpscr = cfg.get('gozG2TLegacyFPSCR',False)
    legacy_fpscr = cfg.get('legacyFPSCR',False)
    sram_sections = cfg.get('sramSections', ())
    assembly, unit = board_sources(target, fixed_dtcm_record=fixed_dtcm_record,
                                   fixed_uart2_rx=fixed_uart2_rx, fixed_uart5_rx=fixed_uart5_rx,
                                   dtcm_layout=dtcm_layout, goz_g2t_legacy_fpscr=goz_g2t_legacy_fpscr,
                                   legacy_fpscr=legacy_fpscr, sram_sections=sram_sections,
                                   h743_power_startup=cfg.get('h743PowerStartup',False),
                                   native_systick=cfg.get('nativeSysTick', False))
    bindings=cfg.get('interruptBindings',[])
    org_flags=[]
    boot_units=()
    if bindings:
        from .interrupts import render_startup,render_org_layout
        assembly=render_startup(target,assembly,bindings)
        org_layout=render_org_layout(target,bindings)
        if org_layout:
            script=out/'apc-irq-org.ld'
            fixed = [binding for binding in bindings if 'orgAddress' in binding]
            if (dtcm_layout=='goz-g2t' and cfg.get('optimizeSize') and len(fixed)==1
                    and fixed[0]['module'].lower()=='udrivefunsew'
                    and fixed[0]['orgAddress']==target.flash_base+0x1000):
                boot_units=G2T_ORG_BOOT_UNITS
            script.write_text(render_org_layout(target,bindings,boot_units=boot_units) if boot_units
                              else org_layout,encoding='ascii')
            org_flags.append('-k-T'+script.name)
    (board/'startup.s').write_text(assembly,encoding='ascii')
    unit_file = board/(target.unit+'.pp')
    unit_file.write_bytes(unit.replace('\n','\r\n').encode('ascii'))
    gnu = Path(backend.tools(cfg)['armGnuBin'])
    def run(args):
        result = backend.checked(args,out,log)
        return result
    run([gnu/'arm-none-eabi-as.exe','-mcpu='+target.cpu,'-mthumb','-o',out/'startup.o',board/'startup.s'])
    # FPC 3.2.2 passes -FE paths to embedded objcopy without quoting.
    # run() uses out as its working directory, so only -FE needs a relative path.
    image_dir = '.' if any(c.isspace() for c in str(out)) else str(out)
    flags = [cfg['compiler'],'-n','-Tembedded','-Cp'+target.arch,'-Cf'+target.fpu,
             *optimizer,'-CX','-XX','-g','-gw2',
             '-FD'+str(gnu),'-XParm-none-eabi-', '-Fu'+str(cfg['rtl']),
             '-Fu'+str(out),'-Fo'+str(out),'-FU'+str(out),'-FE'+image_dir]
    flags += ['-Fu'+str(p) for p in [cfg['source'].parent,*cfg['unitPaths']]]
    run(flags+['-B','-Ur',unit_file])
    placement_flags = []
    if sram_sections:
        from .ram_sections import linker_script

        occupied_dtcm = []
        if 'dtcm' in sram_sections:
            first_absolute_dtcm = cfg.get('firstAbsoluteDTCM')
            if first_absolute_dtcm is not None:
                occupied_dtcm.append(first_absolute_dtcm)
            if fixed_dtcm_record:
                from .absolute_ram import storage_window
                occupied_dtcm.append(storage_window(dtcm_layout)[0])
            if fixed_uart2_rx:
                from .uart2_rx_dma_f767 import buffer_layout as uart2_buffer
                occupied_dtcm.append(uart2_buffer(dtcm_layout)[0])
            if fixed_uart5_rx:
                from .goz_window_uart5_rx import buffer_layout as uart5_buffer
                occupied_dtcm.append(uart5_buffer(dtcm_layout)[0])
        sram_script = out/'apc-sram.ld'
        sram_script.write_text(linker_script(sram_sections, target.name, occupied_dtcm), encoding='ascii')
        placement_flags.append('-k-T'+sram_script.name)
    link_map = ['-Map='+name+'.map'] if cfg.get('recordLinkMap') else []
    link = flags+placement_flags+org_flags+['-k'+option for option in link_map]+[
        '-B','-Wp'+target.linker_device,'-o'+name,cfg['source']]
    try:
        if qspi_xip or target.fpc_device in ('STM32G030F6', 'STM32H743VI'):
            previous = set(out.glob('link*.res'))
            run(link+['-Cn'])
            responses = set(out.glob('link*.res')) - previous
            if len(responses) != 1:
                raise ValueError('Expected one linker script from ArmPascal for the selected memory layout')
            response = responses.pop()
            script_text = response.read_text(encoding='ascii')
            template = get_target(target.linker_device)
            for name_of_memory, origin, size, expected_size in (
                    ('flash', target.flash_base, target.flash_bytes, template.flash_bytes),
                    ('ram', target.ram_base, template.ram_bytes if qspi_xip else target.ram_bytes, template.ram_bytes)):
                expected_origin = template.flash_base if name_of_memory == 'flash' else template.ram_base
                pattern = rf'(?mi)^\s*{name_of_memory}\s*:\s*ORIGIN\s*=\s*0x{expected_origin:08x},\s*LENGTH\s*=\s*0x{expected_size:08x}\s*$'
                replacement = f'    {name_of_memory} : ORIGIN = {origin:#010x}, LENGTH = {size:#010x}'
                script_text, count = re.subn(pattern, replacement, script_text)
                if count != 1:
                    raise ValueError(f'Unexpected {name_of_memory} address in the ArmPascal linker template')
            script_text, count = re.subn(rf'(?mi)^_stack_top\s*=\s*0x{template.stack_top:08x}\s*;',
                                         f'_stack_top = {target.stack_top:#010x};', script_text)
            if count != 1:
                raise ValueError('Unexpected stack address in the ArmPascal linker template')
            script = out/('apc-h743-qspi.ld' if qspi_xip else 'apc-device.ld')
            script.write_text(script_text, encoding='ascii')
            run([gnu/'arm-none-eabi-ld.exe', '-g', '--gc-sections', '-L.', *link_map,
                 *(option[2:] for option in placement_flags+org_flags), '-o', name+'.elf', '-T', script])
        else:
            run(link)
    except RuntimeError as error:
        if not boot_units or 'IRQ003: overlapping interrupt ORG placement' not in str(error):
            raise
        script.write_text(org_layout,encoding='ascii')
        boot_units=()
        run(link)
    for fmt,suffix in [('binary','bin'),('ihex','hex')]:
        run([gnu/'arm-none-eabi-objcopy.exe','-O',fmt,name+'.elf',name+'.'+suffix])
    nm = run([gnu/'arm-none-eabi-nm.exe','-n',name+'.elf'])
    (out/(name+'.symbols.txt')).write_text(nm)
    symbols = {p[2]:int(p[0],16) for line in nm.splitlines() if len(p:=line.split())==3}
    disasm = run([gnu/'arm-none-eabi-objdump.exe','-d',name+'.elf'])
    (out/(name+'.disasm.txt')).write_text(disasm)
    attributes = run([gnu/'arm-none-eabi-readelf.exe','-A',name+'.elf'])
    (out/(name+'.attributes.txt')).write_text(attributes)
    data = (out/(name+'.bin')).read_bytes()
    for binding in bindings:
        vector=binding['vectorIndex']
        entry=symbols['APC_ENTRY_'+str(vector)]
        if 'orgAddress' in binding and symbols[binding['symbol']]!=binding['orgAddress']:
            raise ValueError('IRQ003: Linked interrupt body does not match ORG')
        if struct.unpack_from('<I',data,vector*4)[0]!=(entry|1):
            raise ValueError('IRQ002: ISR symbol/vector mismatch')
        offset=(entry&~1)-target.flash_base
        if data[offset:offset+10]!=bytes.fromhex('10b56c4624f007008546') or data[offset+14:offset+18]!=bytes.fromhex('a54610bd'):
            raise ValueError('IRQ002: Unexpected exception wrapper instructions')
    validate_image(target,data,symbols)
    result = {'status':'passed','profile':profile,'target':target.name,'targetProfile':target.report(),
              'elf':str(out/(name+'.elf')),'flashBytes':len(data),
              'staticRamBytes':symbols['_bss_end']-target.ram_base,
              'sha256':hashlib.sha256(data).hexdigest(),'scope':'core-only build; not peripheral validation',
              'hardwareTested':False,'optimizationFlags':list(optimizer),
              'abi':'soft-float; no FPU initialization' if target.fpu=='SOFT' else 'core-register float arguments; hardware FPU initialized',
              'interruptBindings':bindings}
    if sram_sections:
        from .ram_sections import placements
        additional_ram = placements(sram_sections, symbols, target.name, occupied_dtcm)
        if additional_ram:
            result['additionalRam'] = additional_ram
    if boot_units:
        result['irqOrgBootUnits'] = list(boot_units)
    if fixed_dtcm_record:
        from .absolute_ram import record_window, storage_window
        start_address, end_address = record_window(dtcm_layout)
        result['fixedDTCMRecord'] = {'address': start_address, 'bytes': end_address - start_address}
        first_store, end_store = storage_window(dtcm_layout)
        if (first_store,end_store)!=(start_address,end_address):
            result['fixedDTCMStorage'] = {'address':first_store,'bytes':end_store-first_store}
        if dtcm_layout is not None:
            result['dtcmLayout'] = dtcm_layout
    from .startup_fpscr import startup_fpscr_bits
    fpscr_bits = startup_fpscr_bits(target.name,target.fpu,dtcm_layout,legacy_fpscr=legacy_fpscr,
                                   goz_g2t_legacy_fpscr=goz_g2t_legacy_fpscr)
    if fpscr_bits:
        result['startupFPSCRSetBits'] = fpscr_bits
    if fixed_uart2_rx:
        from .uart2_rx_dma_f767 import buffer_layout
        address, byte_size, transfers = buffer_layout(dtcm_layout)
        result['fixedUART2RxDMABuffer'] = {'address': address, 'bytes': byte_size, 'transferBytes': transfers}
    if fixed_uart5_rx:
        from .goz_window_uart5_rx import buffer_layout
        address,byte_size,transfers=buffer_layout(dtcm_layout)
        result['fixedUART5RxDMABuffer'] = {'address': address, 'bytes': byte_size, 'transferBytes': transfers}
    if not cfg.get('deferResultPublication'):
        marker.write_text(json.dumps(result,indent=2)+'\n')
    print(f"BUILD OK: {name}; {target.name}; Flash {len(data)}/{target.flash_bytes}; RAM {result['staticRamBytes']}/{target.ram_bytes}; {profile}")
    return result
