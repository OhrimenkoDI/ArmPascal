# Импортированная ёмкость Ethernet-пакета в GOZ-Window

ARM Pascal разрешает `Array[имя]` со скалярным элементом, когда имя соответствует единственной видимой публичной типизированной целой константе из прямого `USES`. Значение должно быть положительным целым литералом, помещаться в объявленный тип и проходить действующую проверку ёмкости. Местное объявление продолжает разрешаться по прежним правилам. Два видимых объявления, транзитивный импорт, недоступная секция и неподтверждённое выражение сохраняют MP019.

В GOZ-Window `HAL_Ethernet.mpas(80)` объявляет `ETH_MAX_PACKET_SIZE: DWord = 1524`. `Drv_Ethernet.mpas(551)` использует это имя в поле `TEth_Pkt.Buf`. Буфер занимает 1524 байта, к нему добавляется четырёхбайтовый `Len`. В [GOZWindow.lst](../legacy-snapshots/listings-20261207/GOZ-Window/GOZWindow.lst) команды по адресам `0x080060AC` и `0x080060B0` вычисляют адрес `Snd` со смещением 1528 и адрес следующего поля `wEther` со смещением 3056.

## Проверки

- Все девять значений совпали в изолированных mPARM и ARM Pascal Debug/Release для STM32F767ZI. Получены размеры 1524 и 1528, смещения 4, 1528 и 3056, ожидаемые байты на границе и сохранность соседних `DWord`. Генератор ARM Pascal выдал диапазон `0..1523`. [Результаты](f767-imported-array-count-tests.json)
- Прошли 352 модульных теста. Проверены местная константа, видимость `implementation USES`, два владельца, затенение, переполнение исходного типа и неподтверждённое выражение.
- Полный импорт прошёл поле `Buf`. Следующая остановка находится в `Drv_Ethernet.mpas(2951,41)` на `NOP` в числовой ветви `CASE`. Плата в этом этапе не использовалась.

```powershell
$env:PYTHONPATH='.;tmp/testdeps'
python tests/run_f767_imported_array_count.py
python apc.py build legacy-snapshots/autonomy-20261206/GOZ-Window/GOZWindow.mppar --include-dir legacy-snapshots/include-dependencies/2a0aa9370b00a96b --profile release --output build/f767-imported-array-count/goz-window --fix goz-window-ether-addresses --fix goz-window-move --fix goz-window-hal-byte-access --library systick-f767 --library uart2-rx-dma-f767
```
