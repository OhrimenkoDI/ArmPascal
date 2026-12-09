"""CPU flags exposed to the compatibility preprocessor."""
KNOWN_PREDEFINED=frozenset(name.lower() for name in [
    'ARM','ARM_M0','ARM_M3','ARM_M4','ARM_M7','HW_DEBUG','STM32',
    'STM32F0XX','STM32F1XX','STM32F4XX','STM32F7XX','STM32G0XX','STM32H7XX',
    'STM32G030F6','STM32G030F6_Experimental','STM32F103RB','STM32F401CC','STM32F401RC',
    'STM32F401RE','STM32F405RG','STM32F407VG','STM32F767ZI','STM32H743VI','STM32H723ZG'])


def predefined_flags(target):
    profiles={'STM32G030F6':('ARM_M0','STM32G0XX','STM32G030F6_Experimental'),
              'STM32F103RB':('ARM_M3','STM32F1XX','STM32F103RB'),
              'STM32F401CC':('ARM_M4','STM32F4XX','STM32F401CC'),
              'STM32F401RC':('ARM_M4','STM32F4XX','STM32F401RC'),
              'STM32F401RE':('ARM_M4','STM32F4XX','STM32F401RE'),
              'STM32F405RG':('ARM_M4','STM32F4XX','STM32F405RG'),
              'STM32F407VG':('ARM_M4','STM32F4XX','STM32F407VG'),
              'STM32F767ZI':('ARM_M7','STM32F7XX','STM32F767ZI'),
              'STM32H743VI':('ARM_M7','STM32H7XX','STM32H743VI'),
              'STM32H723ZG':('ARM_M7','STM32H7XX','STM32H723ZG')}
    if target not in profiles:raise ValueError('TARGET001: No verified predefined flags for '+str(target))
    return {s.lower() for s in ('ARM','STM32',*profiles[target])}
