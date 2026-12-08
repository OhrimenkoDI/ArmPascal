# Локальный указатель ^string[1] в GOZ-Window

`SendBufUDPDMA` присваивает локальному `st:^string[1]` входной `p1:^byte` и передаёт `st` в параметр `pbuf:^byte` процедуры `SendUDPData`. ARM Pascal переводит эту локальную переменную в `System.PByte`. Первое присваивание проверяется по типу входного параметра. Дальнейшие употребления допускаются на позиции подтверждённого `^Byte` по значению в прямом импорте. Разыменование строкового псевдонима, передача его адреса, повторное присваивание и квалифицированный вызов отклоняются. Неиспользуемые псевдонимы в двух UART-модулях проходят тот же разбор.

Штатный листинг `SendBufUDPDMA` показывает присваивание адреса через `MOV` и передачу адреса и счётчика в `SendUDPData` через стек. Получатель читает счётчик инструкцией `LDRH`. При исполнении сохранённого BIN с `n=0x10005` в `SendUDPData` поступил исходный адрес `0x20008000` и полный счётчик 65541. В `memcpy` поступил тот же адрес и длина 5. Скопированы байты `91 00 A4 FF 03`, включая данные после внутреннего нуля. Исполнение завершено до `Ether_Send`. [Листинг передачи](../legacy-snapshots/listings-20261207/GOZ-Window/GOZWindow.lst#L16985) · [Листинг копирования](../legacy-snapshots/listings-20261207/GOZ-Window/GOZWindow.lst#L15170) · [Машинная проба](goz-window-udp-string-pointer-native.json)

mPARM и ARM Pascal Debug/Release воспроизвели все семь контролируемых значений. Проба сверяет укороченный до `Word` счётчик, совпадение адреса и пять скопированных байтов. В этой форме `string[1]` участвует только в объявлении псевдонима, длина пакета берётся из отдельного параметра. Прошли 294 общих теста. [Результаты ARM-проб](byte-string-pointer-alias-tests.json)

Импорт GOZ-Window с `systick-f767` и `uart2-rx-dma-f767` проходит указатель и останавливается на `SendUDPBuf[0]:='@'` в `uEtherFun.mpas:26`. Доступ к плате не использовался.

```powershell
$env:PYTHONPATH='.;tmp/testdeps'
python -m unittest discover -s tests -p 'test_*.py'
python tests/audit_goz_f767_udp_string_pointer.py
python tests/run_byte_string_pointer_alias.py
python apc.py build legacy-snapshots/autonomy-20261206/GOZ-Window/GOZWindow.mppar --include-dir legacy-snapshots/include-dependencies/2a0aa9370b00a96b --profile release --output build/byte-string-pointer-alias/goz-window --fix goz-window-ether-addresses --library systick-f767 --library uart2-rx-dma-f767
```
