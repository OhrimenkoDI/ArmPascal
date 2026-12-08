# Побайтовый обход ^THostName в GOZ-Window

ARM Pascal распознаёт локальный указательный тип `P = ^T` для `T = String[N]`, когда все его применения подтверждены в одной закрытой процедуре. Параметры передаются по значению. Чтения и записи входят в один цикл `0..SizeOf(T)-1` и используют непосредственный обмен с локальным `Byte`. Вызовы передают адреса строк с той же вместимостью. Запись через адрес константы, неподтверждённое разыменование, изменение счётчика, вызов через адрес процедуры и выход за проверенную форму остаются MP016.

В `Drv_Ethernet.mpas` тип `pHostName` объявлен на строке 102. Процедура `HostName_Upper` находится на строках 825–838. Её два вызова на строках 1750–1751 передают адреса `HostCfg`, `HostNet` и `Eth_Config.HostName`. В [GOZWindow.lst](../legacy-snapshots/listings-20261207/GOZ-Window/GOZWindow.lst) команда `LDRB` находится по адресу `0x080038E6`, `STRB` по `0x0800391E`. Команда сравнения с 16 по адресу `0x08003920` завершает обход после 17-го байта. Условное преобразование меняет только ASCII a–z. Встроенный нулевой байт обход не завершает.

## Проверки

- Все 38 значений совпали в изолированных mPARM и ARM Pascal Debug/Release для STM32F767ZI. Проба проверяет 17 байтов при копировании в поле другой записи и при обработке на месте, хвост после нуля, сохранность исходного байта при копировании и два соседних защитных поля `Word`. Обе ARM-сборки подтвердили совпадение сырых байтов в RAM. После проверки квалифицированных имён сгенерированный Pascal повторно сверили побайтово с обеими испытанными сборками.
- Прошли 326 модульных тестов. Результаты ARM и mPARM сохранены в [f767-fixed-string-pointers-tests.json](f767-fixed-string-pointers-tests.json). Плата в этом этапе не использовалась.
- Полный импорт прошёл `pHostName` и тело `HostName_Upper`. Следующая остановка находится в `Drv_Ethernet.mpas(962,33)`. Обычное поле `Handle.RxFrameInfos.length` попадает в проверку одноимённой строковой функции `Length` и выдаёт MP016.

```powershell
$env:PYTHONPATH='.;tmp/testdeps'
python tests/run_f767_fixed_string_pointers.py
python apc.py build legacy-snapshots/autonomy-20261206/GOZ-Window/GOZWindow.mppar --include-dir legacy-snapshots/include-dependencies/2a0aa9370b00a96b --profile release --output build/f767-fixed-string-pointers/goz-window --fix goz-window-ether-addresses --library systick-f767 --library uart2-rx-dma-f767
```
