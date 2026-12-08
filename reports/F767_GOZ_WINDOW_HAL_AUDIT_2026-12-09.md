# Ассемблерные участки HAL в GOZ-Window

Манифест GOZ-Window включает 25 модулей. При флагах платы `W7`, `W3D` и `ExtPLC` после опций `goz-window-ether-addresses` и `goz-window-move` остаётся 18 активных блоков `asm`. Все находятся в [HAL_STM32F7xx.mpas](../legacy-snapshots/autonomy-20261206/GOZ-Window/Ethernet/HAL_STM32F7xx.mpas).

| Блоки | Строки `asm` | Обнаружены в штатном листинге |
|---|---|---|
| `GetByte`, `SetByte`, `GetWord_`, `SetWord_` | 2757, 2766, 2774, 2784 | Да |
| `GetDWord`, `SetDWord`, `GetDWord_`, `SetDWord_` | 2793, 2802, 2810, 2820 | Да |
| `FillChar` | 2834 | Да |
| `EndianWord`, `EndianDWord` | 2737, 2747 | Нет |
| `MoveEx`, `Delay_Cycle` | 2904, 2917 | Нет |
| `SQRT_F4` | 2951, 2956 | Нет |
| `__DSB`, `__ISB`, `__Set` | 4096, 4104, 4112 | Нет |

Штатные `GetWord_` и `SetWord_` выполняют обмен порядка байтов через `REVSH` и переносят только младшие 16 бит через `STRH`. Варианты `GetDWord_` и `SetDWord_` переставляют четыре байта через `REV`. `GetDWord` и `SetDWord` сохраняют исходный порядок четырёх байтов. [Штатный машинный листинг](../legacy-snapshots/listings-20261207/GOZ-Window/GOZWindow.lst)

## FillChar

Адрес `0x08003888` и инструкции до `BX LR` сверены с неизменённым `GOZWindow.bin` по SHA-256 `8c86c51621dd6968481dc88dccd0e72e3882e563095d056e3862dded187e7570`. Штатная процедура получает адрес в R0, размер в R1 и значение байта в R2. Полные участки по 16 байт заполняются четырьмя `STR`, остаток обрабатывается через `STRB`.

При размере ноль `CBZ R4` переходит к первой байтовой записи и уменьшает нулевой счётчик. В машинной пробе сделано 20 записей за 64 инструкции, возврата нет, R5 = `0xFFFFFFED`. Для размеров 1, 15, 16, 17, 32 и 36 содержимое и границы записи совпали с ожиданием. В текущих вызовах GOZ-Window передаются положительные константы и `SizeOf` записей.

## Барьеры

Штатный листинг GOZ-Window не содержит инструкций `DSB`, `DMB` и `ISB`. Проверка бинарника на Thumb-кодировки всех вариантов этих инструкций также не нашла совпадений. В исходнике HAL процедуры `__DSB` и `__ISB` вызываются при настройке кэшей SCB. В исследуемом образе адресов этих процедур нет.

В [дизассемблировании ARM Pascal SysTick F767 Release](../build/goz-window-systick/release/auto/SysTickProbe.disasm.txt) запись `CTRL` по адресу `0xE000E010` вызывает `StoreRegister`, затем `CompleteControl`. У последней процедуры находятся `DSB SY` по `0x080004B4` с кодом `F3BF 8F4F` и `ISB SY` по `0x080004B8` с кодом `F3BF 8F6F`. `DSB` дожидается завершения предшествующих обращений к памяти в заданной области. `ISB` синхронизирует последующую выборку и исполнение инструкций с новым состоянием процессора.

Инвентаризация и семь нативных проб сохранены в [goz-window-hal-audit-tests.json](goz-window-hal-audit-tests.json). Плата в этом этапе не использовалась.

```powershell
$env:PYTHONPATH='.;tmp/testdeps'
python tests/run_goz_window_hal_audit.py 'C:\Users\OkhrimenkoDI\YandexDisk\2021-ODI\2021-STM\03-GOZ\GOZ-Window\GOZWindow.bin'
```
