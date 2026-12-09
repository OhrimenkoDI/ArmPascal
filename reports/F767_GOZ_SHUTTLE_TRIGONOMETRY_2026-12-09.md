# Бинарно совместимые Sin и Cos в GOZ-Shuttle

Компактный модуль использует операции FPU одинарной точности, разбиение периода на четверти и вычисление отношения двух полиномов по схеме Горнера. На него перенесены 24 вызова в пяти модулях проверенного проекта. План преобразования проверяет SHA-256 исходных файлов и разрешает этот режим для STM32F767ZI с аппаратным FPU и размещением памяти GOZ-Shuttle.

## Размер Windows Release

| Сборка | BIN, байт | Статическая RAM, байт |
| --- | ---: | ---: |
| mPARM, архив | 110 512 | |
| ARM Pascal, `NOCSE` с Sin/Cos RTL FPC | 113 881 | 279 560 |
| ARM Pascal, `NOCSE` с компактной тригонометрией | 107 989 | 279 088 |

В парном эксперименте сборка уменьшилась на 5 892 байта Flash, включая 4 696 байт машинных инструкций, и на 472 байта статической RAM. Она на 2 523 байта меньше архива mPARM (2,28%). Универсальные функции `fpc_sin_real` и `fpc_cos_real` полностью удалены компоновщиком. Штатная Windows Release после интеграции также занимает 107 989 байт.

## Округление аргументов

Штатная процедура mPARM получает угол в binary32. Для команды `cmdDirect` у mPARM используется `VMUL.F32` с константой градусов `0x3C8EFA35`. Простая подстановка функции в эксперименте сохраняла `VMUL.F64` FPC с последующим округлением. Привязка на уровне исходных токенов восстанавливает `VMUL.F32` для проверенных мест и включает точные константы углов для дальномера и маяков.

У архивного mPARM редукция очень больших аргументов теряет дробную часть периода. Например, на Cortex-M7 при стандартном округлении `Sin(1000000000)` вернул +0, а `Sin(-1000000000)` вернул -0. Это поведение сохранено для фиксированного проекта.

## Проверки

- Побитово совпали результат и FPSCR в 134 490 вызовах Sin/Cos на Cortex-M7. Набор включает ближайшие представимые числа около четвертей оборота, углы, случайные битовые значения, субнормальные числа, бесконечности и NaN в пяти режимах FPSCR.
- В 67 245 запусках машинного участка `cmdDirect` совпали значения `CosAng` и `SinAng`, статус команды 255 и FPSCR.
- Прошли 32 сценария `MainCycle`, регрессия Mitsubishi на 1 269 случаях отображения, 372 контрольных суммах, 288 кадрах и две проверки границ строки.

~~~
$env:PYTHONPATH='.;tests;tmp/testdeps'
python tests/build_goz_shuttle.py --windows-adapter --output build/goz-shuttle-arm/release-windows-trig
python tests/run_f767_shuttle_legacy_trig.py build/goz-shuttle-arm/release-windows-trig/build-result.json
python tests/run_f767_shuttle_main_cycle.py --reference build/goz-shuttle-optimizer-off/build-result.json --candidate build/goz-shuttle-arm/release-windows-trig/build-result.json
python tests/run_f767_shuttle_mitsubishi_boardless.py --release build/goz-shuttle-arm/release-windows-trig
~~~

Все проверки повторены на штатном Windows Release с SHA-256 `1710fb70f24c49fcfb81c655b602dff91c0baacbe878b0509eb0af73669e179a`.
