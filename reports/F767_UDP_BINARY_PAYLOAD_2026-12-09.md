# Побайтовое копирование бинарного UDP в GOZ-Window

ARM Pascal переводит `SendUDPBuf[cou] := p1^` в `SendBufHeadCRC32bin`. Источник должен быть непосредственно объявленным `^Byte`, доступным в текущей области. Запись обрабатывает один элемент `Char`-буфера. Другие типы указателей, составное выражение справа и вычисляемый индекс в этой форме остаются под диагностикой.

В штатном BIN `LDRB` по `0x080002DC` читает байт, `STRB` по `0x080002DE` записывает его, а `ADDS R1,R1,#1` сдвигает локальную копию указателя. При пяти входных байтах `91 00 A4 FF 03` машинная трасса зафиксировала пять последовательных чтений и записей по одному байту. При нулевой длине обращений к полезной нагрузке не было. Исполнение завершено до вызова `SendBufUDPDMA`. [Штатный листинг](../legacy-snapshots/listings-20261207/GOZ-Window/GOZWindow.lst#L17308) · [Машинная трасса](goz-window-udp-binary-payload-native.json)

Непустой кадр передал 19 байтов `40 53 54 42 91 00 A4 FF 03 2A 46 35 31 33 31 35 33 44 0D`. Кадр с нулевой полезной нагрузкой составил 14 байтов. CRC совпали с независимым вычислением `zlib.crc32`. В отдельной исполняемой пробе mPARM, ARM Pascal Debug и Release воспроизвели оба кадра и сохранили исходный указатель вызывающего, всего 34 совпавших значения. Прошли 304 теста адаптера. [Результаты ARM-проб](f767-udp-binary-payload-tests.json)

Полный импорт GOZ-Window с `systick-f767` и `uart2-rx-dma-f767` проходит эти присваивания и останавливается на локальном вызове `SendBufHeadCRC32bin('STB',@MainVar,SizeOf(MainVar))` в `uEtherFun.mpas:135`. Следующая форма — литерал в `VAR string` у локальной процедуры. Плата в этом этапе не использовалась.

```powershell
$env:PYTHONPATH='.;tmp/testdeps'
python -m unittest discover -s tests -p 'test_*.py'
python tests/audit_goz_f767_udp_binary_payload.py
python tests/run_f767_udp_binary_payload.py
python apc.py build legacy-snapshots/autonomy-20261206/GOZ-Window/GOZWindow.mppar --include-dir legacy-snapshots/include-dependencies/2a0aa9370b00a96b --profile release --output build/f767-udp-binary-payload/goz-window --fix goz-window-ether-addresses --library systick-f767 --library uart2-rx-dma-f767
```
