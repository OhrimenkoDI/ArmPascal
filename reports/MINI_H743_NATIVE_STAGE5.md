# MiniSTM32H743. SPI4 и ШИМ подсветки

11 декабря 2026 года. Перенесены общие части примеров
`03-LCD_Test` и `07-ADC_Test`. Модули платы `spi` и `tim` находятся в
`examples/MiniSTM32H743/arm-pascal-common`. Библиотеки
`stm32h7xx_hal_spi`, `stm32h7xx_hal_tim` и `stm32h7xx_hal_tim_ex` лежат
в `libraries/stm32cube/h7`.

SPI4 использует D2PCLK1, делитель 8, 8-разрядные кадры MSB first, одну
линию и программный NSS. PE12 и PE14 используют AF5. Скорость GPIO
соответствует каждому примеру SDK: High в 03 и Medium в 07. Перенесены
блокирующие передача и приём, завершение передачи по EOT, освобождение
после тайм-аута и обработка MODF. TIM1 использует PSC=11, ARR=999,
PWM1 и комплементарный выход CH2N на PE10/AF1. Проверены обновление
CCR2, сохранение настроек CH1 и порядок разрешения CH2N, MOE и CEN.
Интерфейс рассчитан на используемые конфигурации SPI4 и TIM1. Публичные
записи Pascal имеют собственную раскладку.

## Парная проверка ARM

Сборки Debug и Release прошли один сценарий с эталонной прошивкой C.
Проверенные значения регистров RCC, SPI4, GPIOE и TIM1 и байты FIFO совпали.
В ArmPascal проверены байтовые обращения к TXDR и RXDR, граничные
байты приёмного буфера, тайм-аут, повтор передачи, очистка флага MODF
и отказ для неподдерживаемой конфигурации. В эталоне C при приёме трёх
байтов используется полуслово и байт. В обоих случаях итоговый буфер
одинаков. ARM-модель разрешает доступ к FIFO сразу при наличии места
или данных.

Динамическое число инструкций от входа в HAL-функцию до возврата
включает все вложенные вызовы. Оно относится к коротким транзакциям
без физических ожиданий SPI.

| Транзакция | Debug C / ArmPascal | Release C / ArmPascal |
|---|---:|---:|
| `HAL_SPI_Transmit`, 4 байта | 266 / 433 | 244 / 322 |
| `HAL_SPI_Receive`, 3 байта | 183 / 369 | 177 / 271 |

После встраивания проверки флага и исключения сужения счётчика
в каждом обороте число инструкций исходной Pascal-реализации в Release
снизилось с 411 до 322 для передачи и с 324 до 271 для приёма.
Оставшаяся разница включает вызовы процедур доступа к MMIO и
побайтовое чтение RX FIFO. CubeProgrammer 2.22.0 при перечислении
сообщил `No ST-Link detected`. Такты DWT и электрические сигналы
SPI4 и TIM1 на этом этапе не измерялись.

## Текущие сборки C и ArmPascal

| Цель | Debug Flash C / Pascal, байт | Release Flash C / Pascal, байт | Release статическая RAM C / Pascal, байт |
|---|---:|---:|---:|
| 01-GPIO | 9 560 / 9 097 | 9 996 / 6 069 | 64 / 288 |
| 01-GPIO-W25Qxx | 9 572 / 9 097 | 9 996 / 6 069 | 64 / 288 |
| 02-ExtMem_Boot | 13 300 / 16 317 | 13 956 / 10 341 | 160 / 364 |
| 09-PWR_Test | 5 928 / 7 837 | 5 632 / 5 225 | 64 / 224 |
| 10-FLASH_EraseProgram | 7 100 / 8 921 | 6 656 / 6 005 | 160 / 312 |

Размеры относятся к полным образам, включая разные HAL, RTL и стартовый
код. Повторно прошли ARM-проверки всех пяти вариантов, RTC, QUADSPI,
W25Q64 и границы EABI. Прошли 708 регрессионных тестов ArmPascal.
В нативной матрице четыре полных проекта из одиннадцати. Для 03 ещё
требуются драйвер панели ST7735 и перенос приложения, для 07 также ADC3.

## Воспроизведение

```powershell
python tools/build_mini_h743.py 03-LCD_Test --reference
python tests/check_mini_h743_lcd_transport.py --compare-c
python tools/build_mini_h743_reference.py all
python tests/check_mini_h743_pascal.py
python tests/check_mini_h743_boot.py
python tests/check_mini_h743_rtc.py
python tests/check_mini_h743_qspi.py
python tests/check_mini_h743_w25qxx.py
python tests/run_embedded_eabi.py
python -m unittest discover -s tests -p "test_*.py"
```

Источник находится в соседнем `MiniSTM32H7xx/SDK/HAL/STM32H743`.
Эталон C собирается из побайтовых копий SDK. Для пяти файлов
SPI/TIM обе копии сверены с манифестами сборки.

| Исходник | SHA-256 |
|---|---|
| `03-LCD_Test/Src/spi.c` | `6ab7108951a8239d720d989a9f4c5e049791c36a9b8678cd77b9c6d8aa9bf14d` |
| `03-LCD_Test/Src/tim.c`, `07-ADC_Test/Core/Src/tim.c` | `a633b6940fc21f89ebaef1fe2272606256cd46cb1551d2787bce00c4c6b2e0c4` |
| `07-ADC_Test/Core/Src/spi.c` | `88948a0617da66b981e8cd8cdeb1e216e59da8dd4e71cad1233637b32fc40533` |
| `03-LCD_Test/Drivers/STM32H7xx_HAL_Driver/Src/stm32h7xx_hal_spi.c` | `ae6a30a4381f571a0769997c050d879ef33cc97da1704c0cc5ec068208e8ecd5` |
| `03-LCD_Test/Drivers/STM32H7xx_HAL_Driver/Src/stm32h7xx_hal_tim.c` | `5b130def3b0d7b764fe74aa0a0d666c9bdbaabefcec3888573dd1ef3f7aa7a64` |
| `03-LCD_Test/Drivers/STM32H7xx_HAL_Driver/Src/stm32h7xx_hal_tim_ex.c` | `e68833efaef2551776172e544cce994d89a3f69e107941ed8af078cc8dae789e` |
| `03-LCD_Test/Drivers/STM32H7xx_HAL_Driver/Inc/stm32h7xx_hal_rcc_ex.h` | `94acd2586f7ac5acdf02899ccbe0f50ffd6a4d991a75fb43e6cba682214e6e78` |
| `03-LCD_Test/Drivers/CMSIS/Device/ST/STM32H7xx/Include/stm32h743xx.h` | `e326a782256cbbed5bce0c25b229f73dbbd2efed604920c1b3a33c76dc962034` |

Локальный коммит заблокирован запретом записи в `.git/index.lock`.
