# Агрегаты String[N] в постоянной памяти GOZ-Window

Константа уровня модуля с типом `String[N]` теперь допускает список байтов в круглых скобках. Для той же формы разрешён предварительно объявленный однозначный локальный псевдоним `T = String[N]`. Компилятор сохраняет значения всех элементов, дополняет их до `N` нулями и выделяет ещё один нулевой байт. Позиция первого нуля определяет результат `Length`. Инициализатор может содержать до `N` элементов. Изменять константу штатным присваиванием по-прежнему нельзя.

В GOZ-Window декларация `THostName = String[16]` находится в `Drv_Ethernet.mpas(101)`, а инициализатор `cEth_Config_HostName` находится на строке 136. В штатном `GOZWindow.bin` размером 38896 байт (SHA-256 `8c86c51621dd6968481dc88dccd0e72e3882e563095d056e3862dded187e7570`) по адресу `0x0800978D` лежат семь байтов `73 74 6D 33 32 66 37` и десять нулей. В [GOZWindow.lst](../legacy-snapshots/listings-20261207/GOZ-Window/GOZWindow.lst) ссылка на адрес стоит в литеральном пуле `Ether_Init`; присваивание `Config.HostName` вызывает `___CS2S`.

Изолированный mPARM сохранил последовательность `41 00 42 FF` с байтами после первого нуля и вернул `Length=1`. При полной инициализации строкового поля `String[4]` он вернул `Length=4` и `SizeOf=5`. Пятый явный элемент, даже нулевой, выдал диагностику о слишком многих элементах.

Все 25 значений совпали в изолированных mPARM и ARM Pascal Debug/Release для STM32F767ZI. В обоих ARM-профилях 17 байтов совпали в Flash и в RAM после присваивания полю записи. Проверку прошли 324 модульных теста. Результаты сохранены в [f767-string-aggregates-tests.json](f767-string-aggregates-tests.json). Плата в этом этапе не использовалась.

Полный импорт проходит константу `cEth_Config_HostName`. Следующая форма требует отдельной проверки `pHostName = ^THostName` в `Drv_Ethernet.mpas(102,42)`. В штатном `HostName_Upper` по адресу `0x080038D8` `LDRB` и `STRB` применяются ко всем индексам 0–16. Цикл преобразует ASCII a–z и обрабатывает байты после встроенного нуля.

```powershell
$env:PYTHONPATH='.;tmp/testdeps'
python tests/run_f767_string_aggregates.py
python apc.py build legacy-snapshots/autonomy-20261206/GOZ-Window/GOZWindow.mppar --include-dir legacy-snapshots/include-dependencies/2a0aa9370b00a96b --profile release --output build/f767-string-aggregates/goz-window --fix goz-window-ether-addresses --library systick-f767 --library uart2-rx-dma-f767
```
