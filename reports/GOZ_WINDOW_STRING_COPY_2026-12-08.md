# Пользовательская Copy в GOZ-Window

Адаптер разрешает вызов `Copy(Arh,StCRC32t1,LenArh-8,8)` в `uTranslate.mpas`. Он проверяет прямой импорт и сигнатуру `procedure Copy(var source,receiver:string;s,c:word)`. Вызов принимает две изменяемые строки и два последующих аргумента. Существующая диагностика сохраняется для встроенной `System.Copy`, квалифицированных вызовов и неоднозначного импорта.

Проба извлекает объявление и тело `Copy` из снимка `Libs/uLibProc.mpas`. Для `receiver[i-s+1]:=#0` адаптер воспроизводит знаковый 16-битный индекс при известных типах `Integer` и `Word`. В штатном листинге `SXTH` применяется после вычитания и после прибавления единицы. В конце цикла при равенстве верхней границе переход выполняется перед инкрементом. При пустом цикле счётчик сохраняет начальное значение `s`. [Листинг mPARM](../legacy-snapshots/listings-20261207/GOZ-Window/GOZWindow.lst#L16655)

F767ZI с mPARM и ARM Pascal Debug/Release воспроизвели одинаковые 21 байт в ARM-эмуляторе. [Сырые данные и SHA-256 образов](legacy-copy-tests.json)

| Условие | Наблюдавшиеся байты приёмника |
|---|---|
| `s=3,c=8`, отдельный буфер | `44 45 46 47 48 49 4A 4B 00 2D` |
| `s=5,c=1`, отдельный буфер | `46 00 2D` |
| `s=5,c=0`, отдельный буфер | `2D 00 2D` |
| `s=2,c=3`, источник и приёмник совпадают | `43 44 45 00 45` |

При нулевой длине исходная процедура записывает ноль по индексу 1 и сохраняет байт по индексу 0. Проба покрывает показанные случаи в пределах буферов. Все 270 тестов адаптера прошли.

В полном импорте следующая диагностика `MP022` возникает в `uTranslate.mpas:70`. Имя бита `NeedTestCRC32` экспортирует `uPerf`, а одноимённый формальный параметр `CalcCRC32st` из `uCRC32` ошибочно учитывается как публичное объявление в проверке конфликта. Проверка проводилась без платы.

```powershell
$env:PYTHONPATH='.'
python -m unittest discover -s tests -p 'test_*.py'
python tests/run_legacy_copy.py
python apc.py build legacy-snapshots/autonomy-20261206/GOZ-Window/GOZWindow.mppar --include-dir legacy-snapshots/include-dependencies/2a0aa9370b00a96b --profile release --output build/legacy-copy/goz-window --fix goz-window-ether-addresses
```
