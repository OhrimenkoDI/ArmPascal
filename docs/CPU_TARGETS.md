# Цели CPU и проверка исполнения

Добавлены CLI-профили `--target` для фактических микроконтроллеров из восьми
снимков проектов. Полная совместимость этих проектов ещё не достигнута.
Рабочий аппаратный стенд G030 и его расширение VS Code не изменялись.
Новые цели пока доступны через `apc.py`, не через прошивку/отладку VS Code.

| Цель | Архитектура | Flash | Используемая RAM | IRQ |
|---|---|---:|---|---:|
| STM32G030F6 | ARMv6-M / M0+ | 32 KiB | 0x20000000, 8 KiB | 32 |
| STM32F103RB | ARMv7-M / M3 | 128 KiB | 0x20000000, 20 KiB | 43 |
| STM32F401CC | ARMv7E-M / M4 | 256 KiB | 0x20000000, 64 KiB | 85 |
| STM32F401RC | ARMv7E-M / M4 | 256 KiB | 0x20000000, 64 KiB | 85 |
| STM32F401RE | ARMv7E-M / M4 | 512 KiB | 0x20000000, 96 KiB | 85 |
| STM32F405RG | ARMv7E-M / M4 | 1 MiB | 0x20000000, 128 KiB SRAM1+2 | 82 |
| STM32F407VG | ARMv7E-M / M4 | 1 MiB | 0x20000000, 128 KiB SRAM1+2 | 82 |
| STM32F767ZI | ARMv7E-M / M7 | 2 MiB | 0x20020000, 384 KiB SRAM1+2 | 110 |
| STM32H743VI | ARMv7E-M / M7 | 2 MiB | 0x24000000, 512 KiB AXI SRAM | 150 |
| STM32H723ZG | ARMv7E-M / M7 | 1 MiB | 0x24000000, 128 KiB AXI SRAM1 | 163 |

Обычные данные и стек размещаются в SRAM1+SRAM2 у F767 и в AXI SRAM у H743/H723.
У H723 используется постоянно выделенная AXI SRAM1. Совместное окно AXI/ITCM не используется.
У H743 проверены GPIO A–K и векторы `iv` с обёртками `ICS_AUTO`.
[Проверка STM32H743VI](../reports/STM32H743VI_GPIO_IRQ_2026-12-09.md).
У F767 проверено фиксированное окно MainVar в DTCM. [Раскладка и запуск](../reports/F767_MAINVAR_LAYOUT_2026-12-08.md).
Для F103RB используется селектор FPC STM32F103XB. F401 и F407 профили были в FPC. У F407 CCM не входит в область линковки, зарезервированный слот IRQ 79 равен нулю. F405/F767/H743/H723 добавлены воспроизводимым патчем таблиц
компилятора и линковщика. G030 использует прежний backend.

По умолчанию CLI выбирает аппаратный FPU, если он доступен. На STM32F401, STM32F405 и STM32F407 используется
`FPV4_S16` для 32-битного `Real`. На F767/H743/H723 используется совместимое
подмножество `VFPV3_D16` для `Real` и 64-битного `Extended`.
STM32G030 и STM32F103 работают программно. `--fpu soft` и директива
`{$FPUTYPE SOFT}` выбирают программный режим для всего проекта.
Конфликт настроек диагностируется. Все модули и RTL используют одну
конфигурацию, вызовы передают вещественные аргументы через регистры ядра.
[Проверка аппаратного FPU](../reports/ARM_FPU_2026-12-08.md).

Startup копирует данные, очищает BSS, устанавливает VTOR и
вызывает Pascal main. В аппаратном режиме он открывает доступ к CP10/CP11
и включает автоматическое сохранение FP-контекста без отложенной записи.
На H743 и H723 startup перед копированием .data записывает нули во всю
область AXI SRAM, выделенную компоновщиком, выровненными парами слов.
Профиль H723 сохраняет заданную платой конфигурацию питания.
Все незаданные обработчики ведут в остановку.
PLL, частоты, кэши, DMA и периферия новых целей не настраиваются.
ELF/BIN проверяются на границы Flash/RAM, Thumb-адреса векторов, начальный SP
и запас RAM не менее 1 KiB после статических данных. Это не доказывает
отсутствие переполнения стека при произвольной программе или рекурсии.

## Размещение буферов STM32H743VI

Объявите глобальные переменные в нужной секции. Размещение работает
в программе и в модуле, включая сборку проекта .mppar.

~~~pascal
var
  DmaBuffer: array [0..255] of byte; section '.apc.sram_d2';
  BdmaBuffer: array [0..63] of byte; section '.apc.sram_d3';
~~~

D2 SRAM занимает 288 КиБ с 0x30000000. DMA1 и DMA2 видят эту область.
D3 SRAM4 занимает 64 КиБ с 0x38000000 и доступна BDMA.
DMA1 и DMA2 не видят DTCM, а BDMA не видит D2 SRAM.
[ST RM0433](https://www.st.com/resource/en/reference_manual/rm0433-stm32h743-753-and-stm32h750-value-line-advanced-arm-based-32-bit-mcus-stmicroelectronics.pdf#page=131) · [ST DMA interconnect](https://community.st.com/stm32-mcus-60/the-most-probable-reason-to-have-an-issue-with-dma-or-bdma-transfers-on-stm32h7-142147).

Компоновщик выделяет место без образа данных во Flash и проверяет границы.
Стартовый код очищает выделенный диапазон. Для D2 он предварительно
включает тактирование банков. ЦП обращается по имени и индексу.
Адрес для периферии получается через `@DmaBuffer` или `@BdmaBuffer`.
Инициализаторы при объявлении отклоняются. Отчёт о сборке показывает
D2 и D3 отдельными строками и включает адреса переменных.

Стартовый код не включает D-cache. Если приложение включает D-cache,
оно должно задать атрибуты MPU или обслуживать кэш при передаче владения
буфером между процессором и DMA. Выровнены начало и конец секции.
Проверенные детали размещения и запуска приведены в
[отчёте H743 D2/D3](../reports/STM32H743VI_NAMED_DMA_SRAM_2026-12-09.md).

На H743VI и H723ZG конфигурационные регистры DMA1, DMA2,
BDMA и DMAMUX1/2 также можно объявлять как DWord или
непрерывный массив DWord с `absolute`, `volatile` и `sfr`.
[Карта адресов и машинная проба](../reports/STM32H7_DMA_REGISTER_DECLARATIONS_2026-12-10.md).

## Матрица одинарной и двойной точности STM32

В исходниках mikroPascal и ARM Pascal одинарная точность задаётся типом Real (32 бита), двойная — типом Extended (64 бита). Максимальная частота в таблице относится к микроконтроллеру и не задаёт частоту тестового образа.

| STM32 | Ядро | До, МГц | Real, 32 бита | Extended, 64 бита | Статус ARM Pascal | Источник |
|---|---|---:|---|---|---|---|
| F103 | Cortex-M3 | 72 | Программно | Программно | RB в CLI и `.mppar`, [Debug/Release в эмуляторе](../reports/STM32F103RB_FLOAT_ORACLE_2026-12-08.md) | [ST](https://www.st.com/resource/en/datasheet/stm32f103rb.pdf) |
| F401 | Cortex-M4 | 84 | Аппаратно | Программно | CC/RC/RE, Debug/Release в эмуляторе | [ST](https://www.st.com/en/microcontrollers-microprocessors/stm32f401rb.html) |
| F405 | Cortex-M4 | 168 | Аппаратно | Программно | RG в CLI и `.mppar`, [Debug/Release в эмуляторе](../reports/STM32F405RG_PROFILE_2026-12-09.md) | [ST](https://www.st.com/en/microcontrollers-microprocessors/stm32f405rg.html) |
| F407 | Cortex-M4 | 168 | Аппаратно | Программно | VG в CLI и `.mppar`, [Debug/Release в эмуляторе](../reports/STM32F407VG_FLOAT_ORACLE_2026-12-08.md) | [ST](https://www.st.com/en/microcontrollers-microprocessors/STM32F407vg.html) |
| F767 | Cortex-M7 | 216 | Аппаратно | Аппаратно | ZI, Debug/Release в эмуляторе и из SRAM Nucleo | [ST](https://www.st.com/en/microcontrollers-microprocessors/stm32f767zi.html) |
| H743 | Cortex-M7 | 480 | Аппаратно | Аппаратно | VI, Debug/Release в эмуляторе | [ST](https://www.st.com/resource/en/datasheet/stm32h743ig.pdf) |
| H723 | Cortex-M7 | 550 | Аппаратно | Аппаратно | [ZG в CLI и .mppar, Debug/Release в эмуляторе](../reports/STM32H723ZG_FLOAT_ORACLE_2026-12-09.md) | [ST](https://www.st.com/resource/en/datasheet/stm32h723zg.pdf) |

Для включения нового профиля в матрицу `tests/run_fpu_modes.py` задать ожидаемый режим независимо от настроек backend и прогнать один и тот же тест в Debug и Release.

- Проверить размеры Real/Extended и арифметику, включая точное вычисление 16 777 216 + 1 в Extended.
- По дизассемблированию проверить `VMUL.F32` в одинарном аппаратном режиме, вызов `float64_mul` для двойной точности на M4 и `VMUL.F64` на поддерживаемых M7. Для полностью программного режима проверить оба вызова RTL.
- Проверить эквивалентность `--fpu soft` и `{$FPUTYPE SOFT}`, диагностику недоступных режимов и конфликтов, а также настройки CP10/CP11 и барьеры запуска аппаратного FPU.
- Для подключённой платы выполнить ту же числовую пробу, проверить результаты и CFSR/HFSR. Статус исполнения на плате отмечать отдельно от анализа ELF и эмуляции.

STM32G030F6 остаётся действующим полностью программным эталоном. [Воспроизводимые проверки](../reports/ARM_FPU_2026-12-08.md)

## Результат проверки

`python tests/run_targets.py` выполнил **108 сборок и исполнений** на девяти профилях CPU в Debug/Release, по шесть проб на пару. [Регрессия с STM32F405RG](../reports/target-tests-20261209-f405rg.json). Проверены 119 значений в каждой паре CPU/профиль:
типы, длина строк, CRC с явным исправлением границ, два MMIO-значения,
классы/виртуальные методы/деструкторы/исключения/управляемые строки/массивы,
инициализация и финализация модулей. Для типов сохранены два ранее описанных
расхождения с mikroPascal. Пример MMIO проверяет ширину 32 бита и порядок
read/write в фиктивных ячейках, не устройство STM32.

Исторический замер Release с программной арифметикой,
байт Flash / статическая RAM:

| Проба | G030F6 | F401CC/RC/RE | F767ZI | H743VI |
|---|---:|---:|---:|---:|
| TypeProbe | 7541 / 808 | 5709 / 808 | 5809 / 808 | 5969 / 808 |
| StringLengthProbe | 1453 / 492 | 1433 / 488 | 1533 / 488 | 1693 / 488 |
| CpuMmioProbe | 905 / 136 | 801 / 120 | 901 / 120 | 1061 / 120 |
| LegacyCrcProbe, исправленный | 3685 / 332 | 3209 / 332 | 3309 / 332 | 3469 / 332 |
| RuntimeProbe, ООП | 15813 / 2772 | 11141 / 2516 | 11241 / 2516 | 11401 / 2516 |
| LifecycleProbe | 861 / 132 | 925 / 128 | 1025 / 128 | 1185 / 128 |

Разница размеров между F401/F767/H743 здесь связана с таблицей векторов;
для всех используется ARMv7E-M. Это не сравнительный результат оптимизации
под конкретный конвейер M4/M7. Flash включает startup, RTL и векторы.
Детали Debug/Release, SHA прошивок, количество выполненных инструкций и
наблюдавшийся расход стека: `reports/target-tests.json`.
Счётчик инструкций включает запуск программы и не является измерением времени.
Минимальный SP — только наблюдение этого пути исполнения, не максимум стека.
RuntimeProbe резервирует heap; итоговая RAM включает эту резервную область.

На NUCLEO-F767ZI Debug и Release дополнительно исполнены из SRAM. Результаты Real и Extended совпали, CFSR и HFSR равны нулю. [Аппаратная проверка FPU](../reports/F767_RAM_FPU_2026-12-08.md)

## Воспроизведение

```bat
python fpc-arm\rebuild_toolchain.py
python -m pip install --target tmp\testdeps -r requirements-test.txt
python tools\build_test_emulator.py
python tests\run_targets.py
```

Тестовый эмулятор — Unicorn из официальной ревизии
`2bf1098e0defd95dd28553e78f853412e0507958`, ARM-only DLL, с Python bindings
2.1.4. Проверяется SHA фактически загруженной DLL. Исходники и DLL только в
игнорируемом `tmp`, чужой код в репозиторий не добавлялся. Нужны CMake и
Visual Studio 2022 C++ Build Tools. Глобальные пакеты Python не меняются.

Выпущенный Unicorn 2.1.4 ломал Thumb IT state при наблюдении за памятью:
[issue #2309](https://github.com/unicorn-engine/unicorn/issues/2309),
[официальное исправление #2344](https://github.com/unicorn-engine/unicorn/pull/2344).
Тест `tests/test_emulator.py` воспроизводит проблему короткой последовательностью
инструкций независимо от Pascal и проверяет M4/M7 с наблюдением памяти и без.
После исправления тот же ранее падавший RuntimeProbe выполняется правильно.
Штатные ARM-тесты Unicorn также прошли. Исключения эмулятора не подавляются.

## Источники параметров

- [STM32F103RB datasheet](https://www.st.com/resource/en/datasheet/stm32f103rb.pdf)
  и [CMSIS F103xB](https://raw.githubusercontent.com/STMicroelectronics/cmsis-device-f1/master/Include/stm32f103xb.h#L75-L118).
- [STM32F401 reference manual](https://www.st.com/resource/en/reference_manual/dm00096844-stm32f401xbc-and-stm32f401xde-advanced-armbased-32bit-mcus-stmicroelectronics.pdf)
  и [CMSIS F401xC](https://github.com/STMicroelectronics/cmsis-device-f4/blob/master/Include/stm32f401xc.h).
- [STM32F407VG datasheet](https://www.st.com/resource/en/datasheet/stm32f407vg.pdf#page=20)
  и [CMSIS F407xx](https://raw.githubusercontent.com/STMicroelectronics/cmsis-device-f4/master/Include/stm32f407xx.h#L143-L151).
- [STM32F767ZI](https://www.st.com/en/microcontrollers-microprocessors/stm32f767zi.html)
  и [CMSIS F767xx](https://github.com/STMicroelectronics/cmsis-device-f7/blob/master/Include/stm32f767xx.h).
- [STM32H743 datasheet](https://www.st.com/resource/en/datasheet/DM00387108.pdf)
  и [CMSIS H743xx](https://github.com/STMicroelectronics/cmsis-device-h7/blob/master/Include/stm32h743xx.h).

Эмуляция проверяет вычислительное ядро. Новые платы не прошивались;
совместимость прерываний, DMA/cache и реальной периферии не подтверждена.
