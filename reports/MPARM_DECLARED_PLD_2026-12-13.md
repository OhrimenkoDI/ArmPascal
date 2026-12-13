# Позиционный PLD и явная замена библиотеки в CLI mPARM

13 декабря 2026 г. • Нейтральная проба FlagProbe для STM32F401CC

## Воспроизведение

На `3ffe694` проект с `[PLDS] File0=Build.pld` и каталогом `Project defs`
в `[SEARCH_PATH]` собирался успешно без позиционного PLD. Добавление
`Build.pld` к той же команде приводило к `MPARM001: PLD file not found: Build.pld`.
Позиционная проверка искала в каталоге проекта и по четырём `-SP`, пропуская
настроенный в проекте каталог. Проектная сборка при этом уже находила файл.

[Обработчик аргументов](../compat/mparm.py) теперь повторно использует
`build_inputs` для объявленного PLD. Приоритет имеют корень проекта, затем
каталоги `-SP` в порядке команды, затем действующие каталоги проекта.
Независимые дополнительные PLD по-прежнему ищутся в корне и по `-SP`.
При повторном указании одного файла учитывается один набор определений.

В `mparmInvocation.definesPathChecks` для совпавших позиций сохраняются
`index` с нуля в упорядоченном списке `[PLDS]` и абсолютный `path`.
До препроцессора сверяется выбор после захвата блокировки. При появлении
другой версии между разбором команды и блокировкой `MPARM006` указывает
оба пути. Перевод не запускается, успешный JSON отсутствует. При независимом
повторе команды запись строится заново по фактически выбранным файлам.

## Проверенная команда

Из корня ArmPascal запустить [тест](../tests/test_mparm_declared_pld.py).
Вторая команда создаёт синтетические исходники ASCII с CRLF в
`build/mparm-stage-1052`. Ниже приведена и проверена полная команда Debug
для созданных файлов.

```powershell
python -B -m unittest -v tests.test_mparm_declared_pld
python -B tests/test_mparm_declared_pld.py --link-probe
$src = (Resolve-Path build/mparm-stage-1052/debug/source).Path
python -B apc.py mparm --output build/mparm-stage-1052/manual --fpc-settings --emcl-unit "__Lib_USB_32F4xx.emcl=$src\Local\OwnMath.mpas" -- -MSF -DBG -pSTM32F401CC -UICD -LHF -BIN -Y -DL -SSA -RA -O11111114 -fo84 "-N$src\FlagProbe.mppar" "-SP$src\Defs" "-SP$src\ST M4" "-SP$src\Local" "-SP$src\Common" __Lib_Math.emcl __Lib_MathDouble.emcl __Lib_Delays.emcl __Lib_System_4XX.emcl __Lib_GPIO_32F401x_Defs.emcl __Lib_GPIO_32F4x1.emcl __Lib_String.emcl __Lib_Conversions.emcl __Lib_Trigon.emcl __Lib_Button.emcl __Lib_I2C_32F4x1_123.emcl __Lib_UART_126.emcl __Lib_USB_32F4xx.emcl Build.pld FlagProbe.mpas Adjust.mpas Part1.mpas Part2.mpas Part3.mpas Part4.mpas Part5.mpas
```

Имя `__Lib_USB_32F4xx.emcl` здесь служит только для проверки соответствия
аргументов. Функция `OwnMath.Triple` умножает целое число на три. Поддержка
USB, эквивалентность API и работа устройства этой пробой не проверялись.
Без явного правила подстановки либо при добавлении пути к имени библиотеки
при том же правиле сохраняется отказ `MPARM001`. Драйвер предупреждает
об опущенном `-UICD` через `MPARM003`, о настройках FPC и известных
библиотеках через `MPARM002`, о запросе подстановки через `MPARM005`.
Закрытые библиотеки и настоящий mPARM не запускались.

## Результаты ARM

Пройдены 6 новых тестов. Вместе с проверками invocation, resolution,
paths и priority пройдены 37 из 37 в отдельном каталоге.
В серии из восьми запусков `apc.py` каждый образ выполнен в модели
Unicorn Cortex-M4 до маркера `0x600D0105`. В каждом листинге ровно
по одному `bl` к `OwnMath.Triple` и `Adjust.PlusTwo`.
При сборке из проекта, с позиционным PLD и при повторе из другого рабочего
каталога по аргументам результата получены одинаковые BIN и листинги в
пределах профиля. Приоритетный `Defs/Build.pld` меняет только третий
проверяемый результат. Для Release добавлен `--profile release`.

| Профиль | Источник PLD | Значения | SHA-256 BIN |
| --- | --- | --- | --- |
| Debug | Проект | `[42, 17, 101]` | `84c8d4b59e3eb27ca1fdeb5b63735a56b9ce764712a5f364b2d760626e48a92a` |
| Debug | Первый -SP | `[42, 17, 202]` | `326b71087d02c973b53c1584ae2eb19f23e9773ce3179313392e629470ae7071` |
| Release | Проект | `[42, 17, 101]` | `9247aea5d36103bfb76024b78e1f1a15a8f5f5e154b70be4e6ba122319167a71` |
| Release | Первый -SP | `[42, 17, 202]` | `79121de47c21f91114de9c4bed8315a6cec492213e8a76efaa1810db47b721fc` |

Дополнительный запуск приведённой команды PowerShell воспроизвёл SHA-256
Debug и `mparmInvocation` позиционного варианта. Хеш компилятора и хеш
компилятора RTL в серии совпадают с
`2a363b037823de42eb1ebba1058d7371ed2fd996fd04a6a8a62d7501a17c5cb8`.
