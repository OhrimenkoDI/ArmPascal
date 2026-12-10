"""Checked SPI1 control fields used by the H743 W25Q64 driver."""

LIBRARY = 'spi1-h743'
TARGET = 'STM32H743VI'
UNIT = 'MikroSPI1H743'
REGISTERS = frozenset(f'spi1_{name}' for name in ('cr1','cr2','cfg1','cfg2','ier','sr','ifcr'))
ALIASES = {
    'spe_bit':(UNIT,'SPI1_CR1',0),
    'cstart_bit':(UNIT,'SPI1_CR1',9),
    'ssi_bit':(UNIT,'SPI1_CR1',12),
    'spi1rst_bit':('MikroClockRegistersH7','RCC_APB2RSTR',12),
    'spi1en_rcc_apb2enr_bit':('MikroClockRegistersH7','RCC_APB2ENR',12),
    'gpioben_bit':('MikroClockRegistersH7','RCC_AHB4ENR',1),
    'gpioden_bit':('MikroClockRegistersH7','RCC_AHB4ENR',3),
}
OWNED = (REGISTERS | ALIASES.keys() | {'__spi_config','spi1_init_advanced'}
         | {f'_spi_{name}' for name in ('fpclk_div32','master','8_bit','clk_idle_low',
                    'first_clk_edge_transition','msb_first','ss_disable','ssm_enable','ssi_1')})


def lower(tokens,path):
    from .frontend import CompatibilityError

    keys = [token.text.casefold() for token in tokens]
    edits = []
    for i, key in enumerate(keys):
        if key not in ALIASES:
            continue
        owner, register, bit = ALIASES[key]
        if (i==0 or keys[i-1] not in ('begin',';','then','else','do','repeat',':')
                or keys[i+1:i+2]!=[':='] or keys[i+2:i+3] not in (['0'],['1'])
                or keys[i+3:i+4] not in ([';'],['end'],['else'])):
            raise CompatibilityError(path,tokens[i],'MP024','SPI1 control requires a direct literal bit write')
        address = f'@{owner}.{register}'
        load = f'MikroCompat.__APCVolatileLoad32({address})'
        mask = f'${1<<bit:X}'
        operation = f'or {mask}' if keys[i+2]=='1' else f'and not System.LongWord({mask})'
        code = f'MikroCompat.__APCVolatileStore32({address}, {load} {operation})'
        if owner=='MikroClockRegistersH7':
            code = f'begin {code}; {load} end'
        edits.append((tokens[i].start,tokens[i+2].end,code))
    return edits
