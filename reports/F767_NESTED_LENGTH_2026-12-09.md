# Вложенное поле Length в GOZ-Window

ARM Pascal сохраняет прямой путь к целочисленному полю `Length` обычной записи. Каждый вложенный тип ищется в модуле, объявившем содержащую запись. Одноимённый дочерний тип из модуля-потребителя не влияет на найденное поле. При наличии структурного `WITH` проверка допускает пути вне его заголовка и тела. Доступ через указатель, массив или неизвестный корневой тип в этом этапе сохраняет диагностику.

В `Drv_Ethernet.mpas(962)` параметр `VAR Handle: TEth_HandleTypeDef` используется в выражении `Handle.RxFrameInfos.length`. Обе записи объявлены в `HAL_Ethernet.mpas(787–805)`. В штатном [GOZWindow.lst](../legacy-snapshots/listings-20261207/GOZ-Window/GOZWindow.lst) команды по адресам `0x0800703E–0x08007044` вычисляют смещение `48 + 12` от адреса `Handle` и читают `DWord` через `LDR`.

## Проверки

- Все семь значений совпали в изолированных mPARM и ARM Pascal Debug/Release для STM32F767ZI. Проба проверяет смещение 60, чтение и запись четырёх байтов, соседнее поле, отдельный блок `WITH` и штатный вызов `Length` для строки. Результаты сохранены в [f767-nested-length-tests.json](f767-nested-length-tests.json).
- Прошли 330 модульных тестов. Отдельно проверены одноимённый дочерний тип, отсутствующее поле в настоящем владельце, указатель, элемент массива, область `WITH` и попытка вызвать числовое поле как функцию.
- Полный импорт прошёл обращение к полю на строке 962. Следующая остановка находится в `Drv_Ethernet.mpas(1106,37)`. Там `IP^.Length` передаётся по `VAR` в `GetWord_` и сохраняет MP016 проверки одноимённой строковой функции. Плата в этом этапе не использовалась.

```powershell
$env:PYTHONPATH='.;tmp/testdeps'
python tests/run_f767_nested_length.py
python apc.py build legacy-snapshots/autonomy-20261206/GOZ-Window/GOZWindow.mppar --include-dir legacy-snapshots/include-dependencies/2a0aa9370b00a96b --profile release --output build/f767-nested-length/goz-window --fix goz-window-ether-addresses --library systick-f767 --library uart2-rx-dma-f767
```
