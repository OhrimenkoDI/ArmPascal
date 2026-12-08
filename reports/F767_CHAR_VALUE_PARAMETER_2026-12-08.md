# Параметр Char по значению в Trans485

ARM Pascal поддерживает операции `Trans485` над локальным параметром `byterw:Char`. Понижение применяется внутри тела однозначной функции с одним параметром `Char` по значению и результатом `Byte`. Локальный вызов принимает `Char`, литерал одного байта или элемент проверенной строки. Для записи в строковый буфер используется `Byte`, а для аргумента и сравнений сохраняется `AnsiChar`. Пробы сохраняют диагностику для `var`, `const` и вызова по импорту с литералом.

В штатном листинге `CMP R0,#36` распознаёт `$`, `CMP R0,#13` распознаёт CR, после которого `MOVS R0,#0` меняет копию параметра. `STRB R0,[R1,#0]` записывает байт по вычисленному адресу буфера. Вызов `Trans485(DispSt[i])` загружает аргумент через `LDRB` перед `BL`. [Штатное тело](../legacy-snapshots/listings-20261207/GOZ-Window/GOZWindow.lst#L15259) · [Вызов со строковым элементом](../legacy-snapshots/listings-20261207/GOZ-Window/GOZWindow.lst#L15225)

Функция в пробе воспроизводит строки подготовки и записи байта из GOZ-Window и возвращает состояние после CR. mPARM и ARM Pascal Debug/Release дали 17 одинаковых значений. `$` сбрасывает состояние, CR записывается как ноль, исходный аргумент вызывающего сохраняет значение 13. Строковый элемент `Z` и `#255` записываются как 90 и 255. При записи из состояния 255 байт попадает в `Arh[255]`, затем состояние становится 0. В исходнике `state:Byte` и условие `state>6000`, поэтому проверка не предотвращает это переполнение. [Результаты ARM-проб](char-value-parameter-tests.json)

280 общих тестов прошли. Полный импорт GOZ-Window проходит понижение `Trans485` и останавливается на `TestFirstStr(5,'EHLO!',arh)` в `uTranslate.mpas:84` с диагностикой `MP001`. Следующий отдельный этап — проверка передачи многобайтового литерала в строковый параметр. Плата не использовалась.

```powershell
$env:PYTHONPATH='.'
python -m unittest discover -s tests -p 'test_*.py'
python tests/run_char_value_parameter.py
python apc.py build legacy-snapshots/autonomy-20261206/GOZ-Window/GOZWindow.mppar --include-dir legacy-snapshots/include-dependencies/2a0aa9370b00a96b --profile release --output build/char-value-parameter/goz-window --fix goz-window-ether-addresses
```
