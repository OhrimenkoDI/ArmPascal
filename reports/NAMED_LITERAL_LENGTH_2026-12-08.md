# Length именованной строковой константы на F767ZI

ARM Pascal поддерживает `Length(cVER)` в GOZ-Window. Для прямого вызова `Length` он связывает имя с однозначным модульным объявлением ASCII-литерала. Экспорт из `uMainConst` доступен по прямому `uses`. Компилятор размещает константу с конечным нулём во Flash и использует существующий `MikroStringLength`. Выражение `@cVER` получает адрес первого байта. [Отчёт исполняемых проб](named-literal-length-tests.json)

В штатном листинге `GOZWindow.lst` при `0x08002E18` загружается адрес `_cVER`, а при `0x08002E1A` вызывается `_Length`. Таблица символов указывает `_cVER` по `0x080097AF`, размер 12 байт. Изолированная сборка mPARM и сборки ARM Pascal Debug и Release дали одинаковые результаты в ARM-эмуляторе. Проба считывает `Length`, адрес и каждый байт через указатель. Адрес дополнительно проверяется по содержимому Flash-образа. [Штатный листинг](../legacy-snapshots/listings-20261207/GOZ-Window/GOZWindow.lst#L15893)

| Инициализатор | Длина | Байты во Flash |
|---|---:|---|
| `'GWD20220503'` | 11 | `47 57 44 32 30 32 32 30 35 30 33 00` |
| `'AB'+#0+'CD'` | 4 | `41 42 43 44 00` |
| `''+#0+'ZE'` | 2 | `5A 45 00` |

mPARM удаляет десятичный `#0` из проверенного нетипизированного выражения ещё при формировании данных. Для именованных `''` и `'Q'` обе системы отклоняют `Length`. Существующие правила явного `string[N]` сохранены. Произвольные выражения, квалифицированные имена и затенение отклоняются с `MP016`. Последнее остаётся расхождением совместимости. С глобальной константой и одноимённой локальной строкой штатный BIN вернул соответственно 11 и 3. [Матрица результатов](named-literal-length-tests.json)

267 тестов адаптера прошли. На неизменённой сборочной копии GOZ-Window с `--fix goz-window-ether-addresses` следующая диагностика указывает на пользовательскую `Copy(Arh,StCRC32t1,LenArh-8,8)` в `uTranslate.mpas:69`. Она объявлена в `Libs/uLibProc.mpas:45`. Адаптер пока применяет общий запрет имени `Copy` в строковых аргументах. Плата в этой проверке не использовалась.

```powershell
$env:PYTHONPATH='.'
python -m unittest discover -s tests -p 'test_*.py'
python tests/run_named_literal_length.py
python apc.py build legacy-snapshots/autonomy-20261206/GOZ-Window/GOZWindow.mppar --include-dir legacy-snapshots/include-dependencies/2a0aa9370b00a96b --profile release --output build/named-untyped-string-length/goz-window --fix goz-window-ether-addresses
```
