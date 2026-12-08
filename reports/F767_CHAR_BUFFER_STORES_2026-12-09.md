# Байтовые записи в Char-буфер GOZ-Window

ARM Pascal переводит односимвольные литералы, явный `Byte` от литерала и присваивание одного элемента проверенной строки в `Char`-буфер. `SendUDPBuf[cou+0..8]` использует проверенный `Word`-индекс и явно сохраняет младшие 16 бит суммы. Обычные числовые операции над элементом `Char` остаются под диагностикой.

В штатном листинге запись `'@'` формирует `0x40` и выполняет `STRB`. Передача `head[i]` использует `LDRB` и `STRB`. Для `cou+1` и следующих смещений mPARM выполняет `UXTH` после сложения и до прибавления адреса буфера. Например, `cou+8` вычисляется по `0x0800056A`, а `UXTH` выполняется по `0x0800056E`. [Штатный листинг](../legacy-snapshots/listings-20261207/GOZ-Window/GOZWindow.lst#L17512) · [Индексы суффикса](../legacy-snapshots/listings-20261207/GOZ-Window/GOZWindow.lst#L17713)

mPARM и F767 ARM Pascal Debug/Release дали восемь одинаковых результатов. Проба включает значения `0x40`, `0xFF`, `0x2A`, два перехода через верхнюю границу `Word` и контроль незаписанного байта. `65535+1` даёт индекс 0, `65531+8` даёт индекс 3. Прошли 298 тестов адаптера. [Результаты ARM-проб](f767-char-buffer-stores-tests.json)

Полный импорт GOZ-Window с `systick-f767` и `uart2-rx-dma-f767` проходит эти записи. Следующая остановка — `ByteToHex(p1^,tres)` в `uEtherFun.mpas:37`. Проверка проводилась без платы.

```powershell
$env:PYTHONPATH='.;tmp/testdeps'
python -m unittest discover -s tests -p 'test_*.py'
python tests/run_f767_char_buffer_stores.py
python apc.py build legacy-snapshots/autonomy-20261206/GOZ-Window/GOZWindow.mppar --include-dir legacy-snapshots/include-dependencies/2a0aa9370b00a96b --profile release --output build/f767-char-buffer-stores/goz-window --fix goz-window-ether-addresses --library systick-f767 --library uart2-rx-dma-f767
```
