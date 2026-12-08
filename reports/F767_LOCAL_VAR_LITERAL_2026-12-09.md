# Локальный VAR-литерал в SendStateB

ARM Pascal переводит локальный вызов `SendBufHeadCRC32bin('STB',@MainVar,SizeOf(MainVar))`. Обёртка объявляется сразу после определения получателя и до места вызова. Сохраняются проверки границ для литерала, запрет передачи его адреса и ограничения на изменение счётчика обхода. Рекурсивный вызов и вызов раньше определения получателя остаются под диагностикой. [Ранее проверенные границы VAR](F767_VAR_STRING_LITERAL_2026-12-08.md)

В штатном `SendStateB` инструкции `STRB` формируют `53 54 42 00` по `SP+4`. В том же вызове `MainVar` передаётся по адресу `0x2000F000` с длиной 240. Исполнение сохранённого BIN сформировало 254-байтовый кадр из подготовленной записи. CRC `3FBB3438` совпал с независимым вычислением. Остановка выполнена перед передачей. [Листинг](../legacy-snapshots/listings-20261207/GOZ-Window/GOZWindow.lst#L17186) · [Машинная проба](goz-window-local-var-literal-native.json)

Отдельная проба mPARM, ARM Pascal Debug и Release воспроизвела 11 значений, включая адрес и размер записи, содержимое временной строки и повторное восстановление `'STB'` после изменения первого байта. Прошли 306 тестов адаптера. [Результаты ARM-проб](f767-local-var-literal-tests.json)

Полный импорт GOZ-Window с `systick-f767` и `uart2-rx-dma-f767` проходит вызов `SendStateB` и останавливается в `Drv_Ethernet.mpas:862` с `MP023`. Модуль содержит отдельное объявление `label Jump_Err`, блоки `WITH` и два обращения к `STK_VAL` снаружи тел `WITH`. Текущая проверка библиотечных имён рассматривает весь модуль. Плата не использовалась.

```powershell
$env:PYTHONPATH='.;tmp/testdeps'
python -m unittest discover -s tests -p 'test_*.py'
python tests/audit_goz_f767_local_var_literal.py
python tests/run_f767_local_var_literal.py
python apc.py build legacy-snapshots/autonomy-20261206/GOZ-Window/GOZWindow.mppar --include-dir legacy-snapshots/include-dependencies/2a0aa9370b00a96b --profile release --output build/f767-local-var-literal/goz-window --fix goz-window-ether-addresses --library systick-f767 --library uart2-rx-dma-f767
```
