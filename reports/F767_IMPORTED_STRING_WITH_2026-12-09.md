# Импортированные строки рядом с WITH в GOZ-Window

Модуль может использовать импортированные строки до и после `WITH <имя> DO BEGIN … END`. Проверка повторно использует определение границ, добавленное для SysTick. Если имя импортированной строки встречается в цели или теле `WITH`, ARM Pascal оставляет MP016, поскольку внутри блока оно может обозначать поле записи. Запреты для указателя или нескольких целей в `WITH` и для областей `CLASS` и `OBJECT` сохранены.

## Проверки

- Изолированная программа с двумя вложенными `WITH` проверяет поля записей, присваивание, конкатенацию, длину и байты импортированной строки. Все 10 значений совпали в mPARM и STM32F767ZI ARM Pascal Debug/Release. Результаты сохранены в [f767-imported-string-with-tests.json](f767-imported-string-with-tests.json).
- Прошли 313 модульных тестов. Отдельно проверены совпадающее поле записи, импортированное имя в цели и теле, простой `WITH` без `BEGIN`, несколько целей и указатель.
- Импорт полного GOZ-Window прошёл проверку импортированных строк. Следующая остановка находится в `Drv_Ethernet.mpas(2507,3)`. Это MP016 из обработки полей записей с сообщением `WITH needs scoped record-field resolution and is not supported`. Плата в этом этапе не использовалась.

```powershell
$env:PYTHONPATH='.;tmp/testdeps'
python tests/run_f767_imported_string_with.py
python apc.py build legacy-snapshots/autonomy-20261206/GOZ-Window/GOZWindow.mppar --include-dir legacy-snapshots/include-dependencies/2a0aa9370b00a96b --profile release --output build/f767-imported-string-with/goz-window --fix goz-window-ether-addresses --library systick-f767 --library uart2-rx-dma-f767
```

## Локальная метка в Ether_Send

Единственная группа `LABEL/GOTO` в снимке GOZ-Window находится в функции `Ether_Send`. Имя `Jump_Err` объявлено на строках 862–863, а цель перехода находится на строке 922. Первый переход расположен на строке 877 перед циклом передачи, второй расположен на строке 895 внутри `WHILE` и выходит из цикла.

В штатном [GOZWindow.lst](../legacy-snapshots/listings-20261207/GOZ-Window/GOZWindow.lst) обе инструкции `B` по адресам `0x08001E80` и `0x08001EBE` направлены на `0x08001F00`. Общая ветка проверяет флаг `ETH_DMASR_TUS`, при установленном флаге сбрасывает его и возобновляет запрос передачи, затем возвращает `False`. Успешная ветка вызывает `HAL_ETH_TransmitFrame` и возвращает `True`, минуя обработчик. Для переноса достаточно локальных именованных меток с переходом внутри одной процедуры. Включение поддержки в штатной сборке проверяется отдельным этапом после прохождения анализа записей.
