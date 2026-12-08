# Сравнение sbit в булевом аргументе CalcCRC32st

ARM Pascal переводит `CalcCRC32st(Arh,StCRC32t2,LenArh-8,NeedTestCRC32=1)` в GOZ-Window. Он разрешает прямой вызов с однозначным импортом сигнатуры `procedure(var string,string; byte; boolean)`. Последний параметр принимает сравнение известного бита с `0` или `1` по значению. Предыдущий счётчик ограничен простой формой без произвольного вызова: литералом, байтовой переменной со смещением или `Length` известной строки. Проверка отклоняет неоднозначный импорт, затенение типов, `var Boolean`, сам бит без сравнения и другие выражения.

Штатный mPARM F767ZI в `uTranslate.mpas:70` читает бит 7, формирует `0` или `0xFFFFFFFF` и передаёт это значение через R3 в `_CalcCRC32st`. В ARM Pascal количество машинных аргументов для открытых массивов отличается. Проверка на входе вызываемой Pascal-процедуры подтвердила то же значение LongBool. [Штатный листинг](../legacy-snapshots/listings-20261207/GOZ-Window/GOZWindow.lst#L15340) · [Результаты ARM-проб](sbit-boolean-argument-tests.json)

| Бит | Сравнение | Байтовый результат | Сырое значение Boolean |
|---:|---|---:|---|
| 0 | `=1` | 7 | `0x00000000` |
| 1 | `=1` | 66 | `0xFFFFFFFF` |
| 0 | `=0` | 66 | `0xFFFFFFFF` |

mPARM, ARM Pascal Debug и Release воспроизвели все шесть значений в эмуляторе F767ZI. Прошли 277 тестов адаптера. Полный импорт прошёл обработку sbit и остановился на отдельной форме `if byterw='$'` в `uTranslate.mpas:48` с диагностикой `MP001`. `byterw` объявлен параметром `Char` по значению. Плата в этом этапе не использовалась.

```powershell
$env:PYTHONPATH='.'
python -m unittest discover -s tests -p 'test_*.py'
python tests/run_sbit_boolean_argument.py
python apc.py build legacy-snapshots/autonomy-20261206/GOZ-Window/GOZWindow.mppar --include-dir legacy-snapshots/include-dependencies/2a0aa9370b00a96b --profile release --output build/sbit-boolean-argument/goz-window --fix goz-window-ether-addresses
```
