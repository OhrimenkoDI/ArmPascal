# Видимость импортированного sbit в GOZ-Window

`uPerf` экспортирует `NeedTestCRC32 : sbit at MainStatus.7`. В `uCRC32` одноимённый `NeedTestCRC32` является параметром `CalcCRC32st`. Адаптер ошибочно включал формальные параметры из интерфейсных заголовков в экспорт модуля и останавливал импорт. После исправления проверка публичного конфликта учитывает объявления интерфейса и пропускает формальные параметры. Внутри модуля формальный параметр по-прежнему учитывается как локальное затенение.

Штатный листинг `uTranslate.mpas:70` на F767ZI показывает чтение через `LDR` с извлечением бита 7 инструкцией `UBFX` и последующий вызов `_CalcCRC32st`. В ARM-пробе условие `if NeedTestCRC32=1` передаёт `true` или `false` в процедуру с одноимённым параметром. mPARM, ARM Pascal Debug и Release воспроизвели результат `[$C0,$F1,$40000080,$25]` для сброшенного и установленного бита. Плата не использовалась. [Штатный листинг](../legacy-snapshots/listings-20261207/GOZ-Window/GOZWindow.lst#L15340) · [Результаты ARM-проб](sbit-public-scope-tests.json)

275 тестов прошли. В тестах сохранён отказ для реального экспортированного конфликта с переменной, константой, элементом перечисления или процедурой, а также для локального параметра, затеняющего sbit. Полный импорт GOZ-Window теперь проходит разрешение имени и останавливается на той же строке с отдельной диагностикой `MP022 sbit occurrence is outside verified assignment/condition expressions`. Следующая форма для переноса — непосредственное сравнение бита в типизированном аргументе процедуры.

```powershell
$env:PYTHONPATH='.'
python -m unittest discover -s tests -p 'test_*.py'
python tests/run_sbit_public_scope.py
python apc.py build legacy-snapshots/autonomy-20261206/GOZ-Window/GOZWindow.mppar --include-dir legacy-snapshots/include-dependencies/2a0aa9370b00a96b --profile release --output build/sbit-public-scope/goz-window --fix goz-window-ether-addresses
```
