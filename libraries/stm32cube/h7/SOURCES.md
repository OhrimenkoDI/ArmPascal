# STM32Cube HAL/CMSIS на ArmPascal для STM32H743

Здесь лежат реализации вызываемых функций HAL/CMSIS и нужных им
внутренних зависимостей. Имена модулей, процедур, типов, полей и констант
соответствуют исходникам в пределах переносимой части. Публичный интерфейс
переносится вместе с реализацией. Внутренние записи ограничены используемыми
полями, если они не передаются внешнему ABI.

| Пример | Нативные варианты | Исходники |
|---|---|---|
| 01-GPIO | Внутренняя Flash, XIP из W25Qxx | `examples/MiniSTM32H743/01-GPIO/arm-pascal` |
| 02-ExtMem_Boot | Загрузчик во внутренней Flash | `examples/MiniSTM32H743/02-ExtMem_Boot/arm-pascal` |
| 03-LCD_Test | 160×80 и 128×160, внутренняя Flash и XIP на W25Qxx | `examples/MiniSTM32H743/03-LCD_Test/arm-pascal` |
| 07-ADC_Test | Проверены зависимости SPI4 и TIM1 | `examples/MiniSTM32H743/arm-pascal-common` |
| 09-PWR_Test | Внутренняя Flash | `examples/MiniSTM32H743/09-PWR_Test/arm-pascal` |
| 10-FLASH_EraseProgram | Внутренняя Flash | `examples/MiniSTM32H743/10-FLASH_EraseProgram/arm-pascal` |
| 11-ExtMem_Boot_USB | Загрузчик во внутренней Flash, USB HID, запись и XIP из W25Qxx | `examples/MiniSTM32H743/11-ExtMem_Boot_USB/arm-pascal` |
| 04–06, 08 | Смешанные сборки доступны | Нативный перенос продолжается |

Сборка использует Pascal-файлы, RTL ArmPascal и его собственный стартовый
код для H743. GNU assembler, linker и objcopy используются как инструменты.
Для нативной сборки HAL SDK и STM32CubeH7 подключать не требуется. Выходная
карта линковки показывает объекты Pascal и стартового кода. `01-GPIO-W25Qxx`
линкуется с `0x90000000` под штатный загрузчик платы. Пример 10 при запуске
стирает и программирует `0x08040000–0x080DFFFF`. Сборщик ограничивает его
образ первыми 256 КиБ банка.

```powershell
python tools/build_mini_h743_pascal.py 01-GPIO --profile release
python tools/build_mini_h743_pascal.py 01-GPIO --variant 01-GPIO-W25Qxx --profile debug
python tools/build_mini_h743_pascal.py 03-LCD_Test --profile release
python tools/build_mini_h743_pascal.py 09-PWR_Test --profile release
python tools/build_mini_h743_pascal.py 10-FLASH_EraseProgram --profile release
python tests/check_mini_h743_pascal.py
python tests/check_mini_h743_rtc.py
```

Отдельная команда `python tools/build_mini_h743_reference.py all` собирает
исходные приложения C с драйверами STM32Cube в `build/mini-h743-c`. Она
использует локальный SDK, каталог STM32CubeH7 и функции чтения ресурсов
из исторического сборщика. [Результаты двух отдельных сборок](../../../reports/MINI_H743_NATIVE_STAGE2.md)

Источник сверки расположен в `MiniSTM32H7xx/SDK/HAL/STM32H743` рядом с
ArmPascal. Заголовки `stm32h743xx.h` и `core_cm7.h` задают регистры и
поля. Реализации сверяются с одноимёнными `Drivers/STM32H7xx_HAL_Driver/Src/*.c`,
а конфигурация платы с `gpio.c`, `rng.c`, `main.c`, `stm32h7xx_it.c` и
`stm32h7xx_hal_msp.c` соответствующего примера. Нужные ассемблерные
инструкции Cortex-M7 находятся в Pascal-процедурах CMSIS и RTL. Тест
`flash_verify.pas` скопирован побайтово из `examples/MiniSTM32H743/support`.

| Исходник | SHA-256 |
|---|---|
| `01-GPIO/Core/Src/main.c` | `9c857b2fcb6ff2e218b734967f43dbae959e8302c1575cf6d974f8120a804ba1` |
| `01-GPIO/Core/Src/gpio.c` | `f43c059332dae93550a48765e2597311d9d451846133b9afe8b8a7e59d8747ad` |
| `01-GPIO/Core/Src/rng.c` | `e75add8a25e8ee7af7baf316cba3c41ce37ca6bd9ceafea01cab82fe2beab06f` |
| `01-GPIO/Core/Src/system_stm32h7xx.c` | `74b65ac6ab3a126bee1cd7a34add5569b8a2e486782337dd1b088f03bd0fbdfb` |
| `01-GPIO/Drivers/CMSIS/Include/core_cm7.h` | `ff629c5bf98a8caadf360d0bcc48e1042fefa19995f7b64855d5e81e4c2e81cb` |
| `01-GPIO/Drivers/CMSIS/Device/ST/STM32H7xx/Include/stm32h743xx.h` | `f8b59093216c56ab81772593d6ba88927b20656c3e96c000f560ba900a3b8dda` |
| `09-PWR_Test/Src/main.c` | `141d16de8c0e54ccdb90c08d2b2aac7c476473eb7c11ce42165c077f79994360` |
| `09-PWR_Test/Src/gpio.c` | `fdd4afd3e85e59d6537e93bb19f1ca542a0552f7f07c34587049db72287e0ec4` |
| `10-FLASH_EraseProgram/Src/main.c` | `4188e2157105eab4120e6b65688de130d5e5ed4839f1609117d250f053b1a63c` |
| `10-FLASH_EraseProgram/Src/gpio.c` | `51bec6db87ba59f0789d8dce3152fa0cfef47fba0181c0fdd6fe98bd521e0b67` |
| `support/flash_verify.pas` | `33e45970e18dff40117f8e431ebd2f51ab87fdb107aeedf63664c737d8ee178b` |

Для `02-ExtMem_Boot` перенесены тактирование LSE/RTC/QUADSPI через RCC,
GPIO в альтернативном режиме и блокирующие операции `stm32h7xx_hal_qspi`.
Проверки ARM покрывают косвенный доступ, опрос статуса, отображение флеш-памяти
и прерывание операции. В `core_cm7` добавлены выключение и обслуживание
кэшей Cortex-M7 при передаче управления. Модули платы `quadspi`, `rtc` и
драйвер `w25qxx_qspi` лежат в `02-ExtMem_Boot/arm-pascal`.
[Проверки и происхождение исходников](../../../reports/MINI_H743_NATIVE_STAGE3.md) ·
[Проверки загрузчика](../../../reports/MINI_H743_NATIVE_STAGE4.md)

Для LCD и ADC перенесены блокирующий SPI4 в однопроводном режиме и PWM
на TIM1_CH2N. Оба модуля платы проверены парным исполнением ARM-кода.
[Команды, сравнение и SHA-256 исходников](../../../reports/MINI_H743_NATIVE_STAGE5.md).

В `03-LCD_Test` также перенесены ST7735, отображение текста и изображений,
анимация подсветки и отображение RTC. `stm32h7xx_hal_clock_tree` настраивает
VOS1, PLL1, делители шин и задержку внутренней Flash. Параметры из Notepad++
передаются компилятору через сгенерированный `lcd_build_config.pas`.
Готовый образ содержит статические Pascal-массивы шрифтов и логотипа.
Исходные массивы берутся из SDK платы, их побайтовые копии и SHA-256
сохраняются в `lcd-source/` рядом с результатами сборки.
[Сравнение с C и проверка на плате](../../../reports/MINI_H743_NATIVE_LCD_2026-12-11.md).

Лицензии [CMSIS](LICENSE-CMSIS.txt) и [STM32 HAL](LICENSE-STM32HAL.txt).
