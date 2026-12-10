"""Adapt the legacy two-pin UART module aggregate for the H743 runtime."""

LIBRARY = 'uart-init-h743'
UNIT = 'MikroUARTInitH743'
TARGET = 'STM32H743VI'
OWNED = (frozenset(f'uart{number}_init_advanced' for number in (1,2,3,4,6,7))
         | frozenset(f'_gpio_module_uart{suffix}' for suffix in
                     ('1_pa9_10','2_pa23','3_pd89','4_pa01','6_pc67','7_pe87'))
         | {'module_struct','_uart_8_bit_data','_uart_noparity','_uart_one_stopbit'})


def lower_module_literals(tokens,path):
    from .frontend import CompatibilityError
    from .sbit_calls import argument_spans

    keys = [token.text.casefold() for token in tokens]
    edits = []
    for i in range(1,len(keys)-3):
        if keys[i-1:i+4]!=[':','module_struct','=','(','(']:
            continue
        groups = argument_spans(keys,i+2)
        if len(groups) not in (1,2):
            raise CompatibilityError(path,tokens[i],'MP025','Expected a pin list and optional configuration list')
        for (first,end), name in zip(groups,('Pins:','; Configs:')):
            entries = argument_spans(keys,first)
            if (keys[first]!='(' or keys[end-1]!=')' or not 1<=len(entries)<=13
                    or any(last!=start+1 or tokens[start].kind not in ('id','number','hex')
                           for start,last in entries)):
                raise CompatibilityError(path,tokens[i],'MP025','GPIO module lists require 1..13 scalar entries')
            edits.extend(((tokens[first].start,tokens[first].start,name),
                          (tokens[end-1].start,tokens[end-1].start,',0'*(13-len(entries)))))
        closing = tokens[groups[-1][1]].start
        tail = '' if len(groups)==2 else '; Configs: ('+','.join(['0']*13)+')'
        edits.append((closing,closing,tail+'; GPIO_Remap: 0'))
        if len(groups)==2:
            comma = tokens[groups[0][1]]
            edits.append((comma.start,comma.end,''))
    return edits
