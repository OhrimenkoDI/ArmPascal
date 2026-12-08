# Чтение и запись полей HAL на STM32F767ZI

Опция `--fix goz-window-hal-byte-access` заменяет десять ассемблерных тел в сборочной копии `HAL_STM32F7xx.mpas` с SHA-256 `73e9c2a117cfaf74a231ecead46694e882e5f136546b45c03eea8a463d013588`. Включены `GetByte`, `SetByte`, `GetWord_`, `SetWord_`, четыре варианта `GetDWord` и `SetDWord`, а также `EndianWord` и `EndianDWord`. Правка сохраняет объявления, ширину обращений и координаты исходника. Она совместима с опцией `goz-window-move`.

Штатный машинный код читает и записывает один байт, полуслово или слово заданной ширины. `GetWord_` и `SetWord_` меняют порядок двух байтов, а `GetDWord_` и `SetDWord_` меняют порядок четырёх. Первоначальный прямой вызов `SwapEndian` на переменной в ARM Pascal Debug приводил к двум `LDRH` из одной области. В исправленном варианте операнд сначала сохраняется в локальном значении нужной ширины, и из исходной области выполняется одно чтение. [Штатный листинг](../legacy-snapshots/listings-20261207/GOZ-Window/GOZWindow.lst)

## Проверки

- Из оригинального `GOZWindow.bin` выполнены 192 машинные пробы восьми связанных процедур. Проверены четыре выравнивания, совпадающий источник и назначение, четыре набора значений, ширины чтения и записи, точные байты и соседние области.
- В ARM Pascal Debug и Release прошли по 224 пробы. Для восьми процедур они совпали со штатным кодом. Две функции `Endian`, отсутствующие в штатном BIN, проверены по независимой перестановке байтов и по одной паре чтения и записи точной ширины. [Трассы и результаты](f767-hal-byte-access-tests.json)
- Прошли 350 модульных тестов. Проверка совместного выбора двух HAL-преобразований оставляет `FillChar` без изменения. Полный импорт с тремя опциями доходит до `Drv_Ethernet.mpas(551,52)` и останавливается на MP019 для импортированной константы длины массива `ETH_MAX_PACKET_SIZE`. Плата в этом этапе не использовалась.

```powershell
$env:PYTHONPATH='.;tmp/testdeps'
$native = 'C:\Users\OkhrimenkoDI\YandexDisk\2021-ODI\2021-STM\03-GOZ\GOZ-Window\GOZWindow.bin'
python tests/run_f767_hal_byte_access.py $native
python apc.py build legacy-snapshots/autonomy-20261206/GOZ-Window/GOZWindow.mppar --include-dir legacy-snapshots/include-dependencies/2a0aa9370b00a96b --profile release --output build/f767-hal-byte-access/goz-window --fix goz-window-ether-addresses --fix goz-window-move --fix goz-window-hal-byte-access --library systick-f767 --library uart2-rx-dma-f767
```
