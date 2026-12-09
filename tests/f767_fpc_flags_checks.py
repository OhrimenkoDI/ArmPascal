"""Machine checks used by the isolated GOZ-Window FPC flag matrix."""

import hashlib
import itertools
import json
import struct

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ, UC_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_FPSCR, UC_ARM_REG_PC, UC_ARM_REG_SP

import run_f767_clock_startup as clock
import run_f767_goz_io as fixed_io
import run_f767_goz_uart as uart
import run_goz_window_startup_fp as startup_fp
import run_goz_window_trans485 as trans485
from audit_goz_window_trans485 import make_cases


BOOT_FAILURES = (None,*clock.FAILURES)
DSB = bytes.fromhex('bff34f8f')
ISB = bytes.fromhex('bff36f8f')


def boot(artifact, failure=None, retained=False):
    metadata,image,symbols = artifact
    cpu = uart.build_machine(image,symbols)
    sp, reset = struct.unpack_from('<II',image)
    cpu.reg_write(UC_ARM_REG_SP,sp)
    windows = [metadata[key] for key in ('fixedDTCMRecord','fixedUART2RxDMABuffer','fixedUART5RxDMABuffer')]
    for window in windows:
        cpu.mem_write(window['address']-1,b'\xa5'*(window['bytes']+2))
    expected = clock.expected_trace(failure,retained)
    if failure is None:
        expected = expected[:-4]  # The standalone probe reads RCC four more times to display clocks.
    start_clock = symbols['MIKROCLOCKHSE8F767_$$_COMPLETESWITCH']
    after_boot, = (value for label,value in symbols.items() if label.startswith('DRV_ETHERNET_$$_ETHER_INIT$'))
    event_index = repetitions = 0
    barriers, stops = [],[]

    def mmio(machine,access,address,width,value,_):
        nonlocal event_index,repetitions
        assert event_index<len(expected),(failure,hex(address),event_index)
        operation,needed,value_needed,times = expected[event_index]
        assert (address,width)==(needed,4),(failure,event_index,address,needed,width)
        if operation=='read':
            assert access==UC_MEM_READ
            if not repetitions:
                uart.store(machine,address,value_needed)
        else:
            assert access!=UC_MEM_READ and value==value_needed,(failure,event_index,value,value_needed)
        repetitions += 1
        if repetitions==times:
            event_index += 1
            repetitions = 0

    def stop(machine,pc,_size,_user):
        stops.append(pc)
        machine.emu_stop()

    def barrier(machine,address,width,_):
        assert width==4
        barriers.append(bytes(machine.mem_read(address,4)))

    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE,mmio,begin=0x40000000,end=0x4002FFFF)
    cpu.hook_add(UC_HOOK_CODE,stop,begin=after_boot,end=after_boot)
    cpu.hook_add(UC_HOOK_CODE,stop,begin=symbols['_haltproc'],end=symbols['_haltproc'])
    cpu.hook_add(UC_HOOK_CODE,barrier,begin=start_clock,end=start_clock+4)
    cpu.emu_start(reset,0,count=6500000)
    assert (event_index,repetitions)==(len(expected),0),(failure,event_index,repetitions)
    successful = failure is None
    assert stops==([after_boot] if successful else [symbols['_haltproc']]),(failure,stops)
    assert barriers==([DSB,ISB] if successful else []),(failure,barriers)
    for window in windows:
        data = bytes(cpu.mem_read(window['address']-1,window['bytes']+2))
        assert data==b'\xa5'+bytes(window['bytes'])+b'\xa5',(failure,window)
    if successful:
        assert uart.load(cpu,0xE000ED08)==uart.FLASH
        assert uart.load(cpu,0xE000ED88)&0x00F00000==0x00F00000
        assert uart.load(cpu,0xE000EF34)&0xC0000000==0x80000000
        assert cpu.reg_read(UC_ARM_REG_FPSCR)==0x20000010
    reset_code = image[(reset&~1)-uart.FLASH:symbols['_haltproc']-uart.FLASH]
    assert reset_code.count(DSB)==reset_code.count(ISB)==3
    return {'reachedEthernet':successful,'waitGroups':len(expected),
            'mmioOperations':sum(row[-1] for row in expected),'clockBarriers':len(barriers),
            'fpscr':cpu.reg_read(UC_ARM_REG_FPSCR) if successful else None}


def uart_dma_init(artifact, purpose):
    _,image,symbols = artifact
    routine = {'USART2':'UUSART2DMA_$$_USART2DMAINIT','UART5':'UUART5DMA_$$_UART5DMAINIT'}[purpose]
    cpu = uart.build_machine(image,symbols)
    uart.store(cpu,uart.RCC+4,0x29403604)
    uart.store(cpu,uart.RCC+8,0x940A)
    uart.store(cpu,uart.RCC+0x30,1<<20)  # DTCM RAM is enabled at reset.
    accesses = []

    def record(machine,operation,address,width,value,_):
        writing = operation==UC_MEM_WRITE
        if not writing:
            value = int.from_bytes(machine.mem_read(address,width),'little')
        accesses.append((writing,address,width,value))

    for start,end in ((0x40000000,0x4002FFFF),(0xE000E100,0xE000E5FF)):
        cpu.hook_add(UC_HOOK_MEM_READ|UC_HOOK_MEM_WRITE,record,begin=start,end=end)
    cpu.emu_start(symbols[routine]|1,uart.EXIT,count=15000)
    assert cpu.reg_read(UC_ARM_REG_PC)==uart.EXIT
    return accesses


def collect(folder, fp_oracle):
    artifact = fixed_io.build_artifact(folder)
    boot_cases = {case or 'cold':boot(artifact,case) for case in BOOT_FAILURES}
    boot_cases['software-reset'] = boot(artifact,retained=True)
    startup = startup_fp.load(folder)
    settings = list(fp_oracle['arm'])
    fp = {row:startup_fp.trace_model(startup,int(row,16)) for row in settings}
    assert all(fp[setting]==startup_fp.flatten(fp_oracle['arm'][setting]) for setting in settings)
    io_events, io_counts = [],[]
    for seed,changing in itertools.product(range(128),(False,True)):
        events,count = fixed_io.execute(artifact,seed,changing)
        io_events.append(events)
        io_counts.append(count)
    _,image,symbols = artifact
    cases = itertools.product((2,5),(9600,57600,115200,54200,1_000_000),(0,0xBACD1234))
    br = {f'{u}-{b}-{p}':uart.audit_uart(image,symbols,u,b,p) for u,b,p in cases}
    for u,invalid in itertools.product((2,5),('descriptor','baud','kernel')):
        uart.audit_uart(image,symbols,u,115200,0,invalid)
    irq = uart.check_irq(image,symbols)
    dma = {purpose:uart_dma_init(artifact,purpose) for purpose in ('USART2','UART5')}
    dispatch = trans485.measure(folder,True,make_cases())['cases']
    observed = {'boot':boot_cases,'initialFP32':fp,'IO':io_events,'UART':br,'IRQ':irq,'DMA':dma,
                'Trans485':[{key:value for key,value in row.items() if key!='executedInstructions'} for row in dispatch]}
    counts = {'bootPaths':len(boot_cases),'fpPaths':len(settings),'ioPaths':len(io_counts),
              'ioInstructionCounts':sorted(set(io_counts)),'uartInitPaths':len(br),'uartRefusedPaths':6,
              'irqPaths':irq,'dmaOperations':{name:len(trace) for name,trace in dma.items()},
              'dispatchPaths':len(dispatch),'dispatchInstructions':sum(row['executedInstructions'] for row in dispatch)}
    return observed,counts


def compare(work, matrix):
    oracle = json.loads((work.parent/'f767-window-startup-fp/oracle.json').read_bytes())
    baseline,base_counts = collect(work/'O2',oracle)
    comparison = {'baseline':base_counts,'images':matrix,'variants':{},'hardwareAccessed':False}
    for variant,metadata in matrix.items():
        if variant=='O2' or metadata['flashBytes']>=matrix['O2']['flashBytes']:
            continue
        candidate,counts = collect(work/variant,oracle)
        different = sorted(key for key in baseline if baseline[key]!=candidate[key])
        comparison['variants'][variant] = {'different':different,'counters':counts}
        print(variant,different or 'matched all machine checks',flush=True)
    comparison['traceSha256'] = hashlib.sha256(json.dumps(baseline,sort_keys=True).encode()).hexdigest()
    return comparison
