# MiniSTM32H743. Тактирование RTC и контроллер QUADSPI

Этап от 10 декабря 2026 года по времени Хельсинки. Для `02-ExtMem_Boot`
реализованы запуск HSE/LSE, выбор LSE для RTC и HCLK для QUADSPI, доступ к
резервному домену и настройка альтернативных функций GPIO. Библиотека
`stm32h7xx_hal_qspi` реализует `HAL_QSPI_Init`, `HAL_QSPI_Command`,
`HAL_QSPI_Transmit`, `HAL_QSPI_Receive`, `HAL_QSPI_AutoPolling`,
`HAL_QSPI_MemoryMapped`, `HAL_QSPI_Abort` и `HAL_QSPI_DeInit`.

| Проверка | Debug | Release |
|---|---|---|
| RTC | Пройдена | Пройдена |
| QUADSPI | Пройдена | Пройдена |
| 01-GPIO, внутренняя Flash | Пройдена | Пройдена |
| 01-GPIO, W25Qxx XIP | Пройдена | Пройдена |
| 09-PWR_Test | Пройдена | Пройдена |
| 10-FLASH_EraseProgram | Пройдена | Пройдена |

ARM-программа RTC проверяет доступ к резервному домену, выбор источников,
BCD и ошибки календаря. ARM-программа QUADSPI проверяет 32-разрядные обращения
к регистрам, байтовый доступ к FIFO, команды с адресом, опрос статуса,
отображение в память, прерывание и тайм-аут. Программа вызывает модуль платы
`quadspi` и проверяет тактирование и альтернативные функции всех шести
выводов QUADSPI в портах B, D и E. Регрессии четырёх вариантов контролируют состав
ARM-образа, регистровые операции и арифметику. Физическая плата в этом этапе
не использовалась.

```powershell
python tests/check_mini_h743_qspi.py
python tests/check_mini_h743_rtc.py
python tests/check_mini_h743_pascal.py
```

Источники для перевода и сверки в соседнем SDK
`MiniSTM32H7xx/SDK/HAL/STM32H743/02-ExtMem_Boot`.

| Исходник | SHA-256 |
|---|---|
| `Core/Src/main.c` | `393dbb65eaed4ce179098b608f4c42218862a19cadfc0c9c445fd41dc8c116a8` |
| `Core/Src/quadspi.c` | `68ffa117be74cb90b6e37373b4e1e58727da293b1352bcb2e9c670401b9f6d2e` |
| `Drivers/BSP/w25qxx/w25qxx_qspi.c` | `a5cfee35bcc439cf3eeba76b59c147aa0b09c1a5e772142eead03d7aa472f752` |
| `Drivers/STM32H7xx_HAL_Driver/Inc/stm32h7xx_hal_qspi.h` | `64a994f46a3823afc2ac40c1b768947ea866466cd03b6477f9c759c3fba5a634` |
| `Drivers/STM32H7xx_HAL_Driver/Src/stm32h7xx_hal_qspi.c` | `ad512e33c6f35915508bac3afa84eaeb56043ae50841164baa6cf0891b53c132` |
| `Drivers/STM32H7xx_HAL_Driver/Src/stm32h7xx_hal_rcc.c` | `2a8912a6eb695767a298e1a439bd993743e15a5c2a9542f0f8f1d7fbf65e18da` |
| `Drivers/STM32H7xx_HAL_Driver/Src/stm32h7xx_hal_rcc_ex.c` | `2f731144e3746007b1b0a3707b3110309a47ec2a39e3aded0203e345abee90a2` |

Готовы 3 из 11 проектов. Для `02-ExtMem_Boot` остаются Pascal-драйвер
`w25qxx_qspi`, переход к внешнему приложению и проверки полных образов.
Далее идут `03`, `04`, `05`, `06`, `07`, `08` и `11`. Для каждого
образа требуется отдельная сборка C для сравнения и проверка карты линковки
ArmPascal на отсутствие объектов C/C++.
