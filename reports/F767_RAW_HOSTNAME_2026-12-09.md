# Одноимённые поля HostName в GOZ-Window

ARM Pascal проверяет тип каждого обращения к `HostName` по записи, которая содержит поле. `TEth_Config.HostName` остаётся строкой `String[16]` из 17 физических байтов. `TNBNS_Options.HostName` использует объявленный в том же модуле `THostName_NBNS = Array[32] of Byte`. Для этого поля адрес, `SizeOf` и индексы сохраняют исходное выражение и размер 32. Проверка охватывает именованный указатель `Opts^` и прямой вложенный путь `Pkts.wNBNS_Opts`.

В штатном [GOZWindow.lst](../legacy-snapshots/listings-20261207/GOZ-Window/GOZWindow.lst) команда `BL Move` по адресу `0x080034AC` передаёт адрес источника `Pkt.Buf+55` в R0, адрес `Opts.HostName` в R1 и 32 в R2. Обратная запись в пакет по адресу `0x0800549C` также передаёт 32. В этом этапе проверяется тип поля. Обработка штатной процедуры `Move` остаётся отдельной задачей.

## Проверки

- Все 37 значений совпали в изолированных mPARM и F767 Debug/Release. Включены 32 сырых байта, внутренний ноль, байт 255 в последней позиции, соседнее поле `Word` и отдельное вхождение `Length` строки. В обеих ARM-сборках физическое содержимое обоих объектов проверено побайтово. Результаты сохранены в [f767-raw-hostname-tests.json](f767-raw-hostname-tests.json).
- Прошёл 341 модульный тест. Приведение указателя, одноимённый массив `Word` и попытка применить строковый `Length` к сырому массиву сохраняют MP016.
- Полный импорт прошёл оба обращения к сырому полю. Следующая остановка находится в `Drv_Ethernet.mpas(1752,44)` на сравнивающей функции `StrCmp(HostNet,HostCfg)`. Плата в этом этапе не использовалась.

```powershell
$env:PYTHONPATH='.;tmp/testdeps'
python tests/run_f767_raw_hostname.py
python apc.py build legacy-snapshots/autonomy-20261206/GOZ-Window/GOZWindow.mppar --include-dir legacy-snapshots/include-dependencies/2a0aa9370b00a96b --profile release --output build/f767-raw-hostname/goz-window --fix goz-window-ether-addresses --library systick-f767 --library uart2-rx-dma-f767
```
