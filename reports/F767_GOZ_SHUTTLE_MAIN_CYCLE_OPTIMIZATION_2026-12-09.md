# Выборочная оптимизация `MainCycle` в GOZ-Shuttle

FPC завершался с `EAccessViolation` при обработке `MainCycle` на `-O2` и на `-O2` с `-Os`. Достаточно локального `{$optimization NOCSE}` внутри пары `{$push}` и `{$pop}`. При включении одного CSE с отключёнными остальными оптимизациями авария повторялась. Вызов `do_optcse` в `fpc-arm/source/compiler/psub.pas` выполняется перед генерацией ARM-кода.

| Настройка `MainCycle` | FPC | BIN, байт | `MainCycle`, байт |
| --- | --- | ---: | ---: |
| Полная оптимизация Release | `EAccessViolation` | | |
| OFF | Собран | 117 033 | 19 680 |
| NOCSE | Собран | 113 881 | 16 936 |
| LEVEL1, PEEPHOLE и SIZE после OFF | Собран | 113 893 | 16 936 |
| Только CSE после OFF | `EAccessViolation` | | |
| CSE дополнительно к LEVEL1, PEEPHOLE и SIZE | `EAccessViolation` | | |

Байтовое сравнение сгенерированных файлов в паре OFF и NOCSE нашло единственное изменение в `uMainCycle.pas`, замену off на NOCSE. Связанный BIN уменьшился на 3 152 байта (2,69%), `MainCycle` на 2 744 байта. Сборка с NOCSE превышает архив mPARM на 3 369 байт (3,05%). На `-O2` без `-Os` размер с NOCSE составил 114 025 байт. Отключение REGVAR, REMOVEEMPTYPROCS, PEEPHOLE, STACKFRAME, TAILREC, LEVEL1, LEVEL2 или SIZE по одному оставляло `EAccessViolation`.

## Машинная проверка

[Тест `MainCycle`](../tests/run_f767_shuttle_main_cycle.py) исполняет связанный ARM-код двух полных сборок с чистым состоянием Cortex-M7 для каждого из 32 вариантов. Комбинируются флаг тика 20 мс, значения 0 и 49 счётчика `LifeBitCnt`, бит 15 в `InpProg`, бит 17 в `MainStatus` и бит 15 в `OutPhys`.

Совпали 384 чтения и записи MMIO по порядку, адресу, ширине и значению, 592 наблюдаемых вызова с аргументами, 1 060 байт DTCM в каждом варианте, контрольные переменные RAM и FPSCR. Процедура проверки камеры 16 раз возвращалась с состоянием отключённой камеры. Эмулятор подставляет RAM для GPIO и таймеров. Ethernet, реальные таймеры и исполнительные устройства требуют проверки на плате.

[Регрессия Mitsubishi](../tests/run_f767_shuttle_mitsubishi_boardless.py) с NOCSE совпала с архивом по таблице в 496 байт, 1 269 вызовам отображения, 372 случаям вычисления контрольной суммы и 288 кадрам приёмника. Две дополнительные проверки границ строки прошли.

Сравниваемые сборки имеют профиль Release для Windows-стенда. Для повторения теста подставьте сохранённые `build-result.json` обеих сборок. Рядом с каждым результатом используются `G3D.bin`, `G3D.symbols.txt` и статистика сборки. Тест сверяет SHA-256 прошивок.

~~~
$env:PYTHONPATH='.;tests;tmp/testdeps'
python tests/run_f767_shuttle_main_cycle.py --reference build/goz-shuttle-optimizer-off/build-result.json --candidate build/goz-shuttle-optimizer-nocse/build-result.json
python tests/run_f767_shuttle_mitsubishi_boardless.py --release build/goz-shuttle-optimizer-nocse
~~~

SHA-256 OFF `0481287b62427fd98613b08318e10219f6acb04c7601b78ee9067c1762309be9`. SHA-256 NOCSE `31eadd2fa3edae0630a430a0d130f49b7349144d573b1d3b3f6d1e0d17a3de84`.
