# Числовое поле Length через именованный указатель в GOZ-Window

ARM Pascal сохраняет прямой доступ к числовому полю `Length` через параметр или переменную явно объявленного типа `P = ^T`. Имя указателя разрешается в текущей процедуре. Тип записи и вложенные поля проверяются по их объявлениям. Квалифицированный корень, приведение указателя в выражении, элемент массива и область `WITH` сохраняют диагностику.

В `Drv_Ethernet.mpas(441–454)` поле `TIPv4_Header.Length` объявлено как `Word` по смещению 2, а `pIPv4_Header` указывает на эту запись. В штатном [GOZWindow.lst](../legacy-snapshots/listings-20261207/GOZ-Window/GOZWindow.lst) последовательность `0x080055D4–0x080055DA` вычисляет адрес `IP+2` и передаёт его в R1 для второго параметра `GetWord_`. Штатная процедура читает полуслово, меняет порядок байтов и записывает полуслово через `VAR`. В исследуемом исходнике также есть чтение `IP^.Length` и аналогичные обращения к полю UDP.

## Проверки

- Все восемь значений совпали в изолированных mPARM и ARM Pascal Debug/Release для STM32F767ZI. Проба подтверждает смещение 2 и передачу напрямую по `VAR`, запись `0xFE81`, обратную запись сетевых байтов `FE 81`, сохранность соседнего байта и поля `Word`, запись вложенного `DWord` через другой именованный указатель. Сырые байты проверены отдельно. Результаты сохранены в [f767-pointer-length-tests.json](f767-pointer-length-tests.json).
- Прошли 334 модульных теста. Проверки включают затенение указателя одноимённым параметром другого типа.
- Полный импорт прошёл числовые поля IPv4 и UDP. Следующая остановка находится в `Drv_Ethernet.mpas(1438,10)` на вызове `Length(Config^.HostName)`, где требуется строковое поле через указатель. Плата в этом этапе не использовалась.

```powershell
$env:PYTHONPATH='.;tmp/testdeps'
python tests/run_f767_pointer_length.py
python apc.py build legacy-snapshots/autonomy-20261206/GOZ-Window/GOZWindow.mppar --include-dir legacy-snapshots/include-dependencies/2a0aa9370b00a96b --profile release --output build/f767-pointer-length/goz-window --fix goz-window-ether-addresses --library systick-f767 --library uart2-rx-dma-f767
```
