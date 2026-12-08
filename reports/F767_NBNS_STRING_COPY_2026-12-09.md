# Граница копирования имени NBNS в GOZ-Window

Для проверенного цикла `FOR I := 0 TO Length(Config^.HostName)-1 DO` ARM Pascal отделяет границу от следующего присваивания. Проверка относится к локальному счётчику `Integer` и одиночному копированию байта из того же строкового поля по индексу `I`. Смещение в индексе назначения остаётся частью присваивания. Арифметика в самой границе и неподтверждённая форма копирования сохраняют MP016.

В [GOZWindow.lst](../legacy-snapshots/listings-20261207/GOZ-Window/GOZWindow.lst) команда `BL Length` по адресу `0x08005354` расположена внутри цикла строки 1780. Команды `SUBS` и `CMP/BGT` пропускают пустую строку. В ARM Pascal граница вычисляется один раз при входе в цикл. Единственный рабочий вызов `NBNS_Process(Eth_Pkts, @Eth_Config)` передаёт независимые статические объекты. Запись пакета в тело цикла не меняет строку конфигурации.

## Проверки

- Все 36 значений совпали в изолированных mPARM и ARM Pascal Debug/Release для STM32F767ZI на длинах 0, 1, 7 и 16. Проверены смещение 99, пробельное заполнение 15 байтов, канарейки по краям, последний байт перед явным обнулением и исходное поле строки. В обоих ARM-профилях зафиксированы четыре вызова `MikroStringLastIndex`, по одному на каждую длину. Результаты сохранены в [f767-nbns-copy-tests.json](f767-nbns-copy-tests.json).
- Прошли 339 модульных тестов. Отдельно отклонены `Word`-счётчик, дополнительное выражение в границе, другой индекс источника, запись в исходное поле и вызов в выражении смещения. Плата в этом этапе не использовалась.
- Полный импорт прошёл форму `Length-1` в NBNS. Следующая остановка находится в `Drv_Ethernet.mpas(1298,50)`. Обычный 32-байтовый `Opts^.HostName` попадает в защиту одноимённого строкового поля.

```powershell
$env:PYTHONPATH='.;tmp/testdeps'
python tests/run_f767_nbns_string_copy.py
python apc.py build legacy-snapshots/autonomy-20261206/GOZ-Window/GOZWindow.mppar --include-dir legacy-snapshots/include-dependencies/2a0aa9370b00a96b --profile release --output build/f767-nbns-copy/goz-window --fix goz-window-ether-addresses --library systick-f767 --library uart2-rx-dma-f767
```
