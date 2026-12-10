# RFGrountH743 полностью собран ARM Pascal

Для STM32H743VI собраны и скомпонованы 14 исходников из
`RFGrountH743.mppar` и шесть дополнительных зависимостей.
Сборка использует проверенную копию проекта и точечные правила
импорта `h743-legacy-clock-startup`, `h743-legacy-double-types`
и `h743-legacy-libproc-math`. Список исключённых модулей пуст.

| Образ | BIN, байт | Статическая RAM, байт |
| --- | ---: | ---: |
| Архивный mPARM от 3 декабря 2026 года | 69 344 | — |
| ARM Pascal Release `-O2` | 58 877 | 9 024 |
| ARM Pascal Debug | 81 221 | 9 024 |

Release занимает на 10 467 байт, или на 15,1%, меньше архивного BIN.
В Release 41 710 байт инструкций Thumb и 17 167 байт данных и заполнения.
Сравнение относится к этим артефактам. Архивный BIN предоставлен
без манифеста исходников. SHA-256 Release
`37640317ba3552a9a5f2f58c8c6aab2beb5276e7b0d83ee70fb115a018c4f23f`.

[Release HEX](../build/h743-full-checkpoint/RFGrountH743/full-release/RFGrountH743.hex) ·
[Release ELF](../build/h743-full-checkpoint/RFGrountH743/full-release/RFGrountH743.elf) ·
[Статистика Release](../build/h743-full-checkpoint/RFGrountH743/full-release/build-statistics.md) ·
[Debug ELF](../build/h743-full-checkpoint/RFGrountH743/full-debug/RFGrountH743.elf).

## Проверка запуска и GPIO

Release и Debug в эмуляторе прошли от Reset до входа в
`USBCDCInit`. Сверены переключение PLL, последовательность
DSB/ISB и 22 машинные записи, включая настройку GPIOE и
выход E3. Саму USB-инициализацию и появление COM-порта
предстоит проверить на физической H743. STM32CubeProgrammer
видит два известных программатора F401 и Nucleo F767ZI.

Опция `gpio-h7` включает тактирование AHB4 и считывает регистр
тактов перед настройкой. Для выхода устанавливает push-pull,
максимальную скорость и сбрасывает подтяжку выбранных линий.
Режим вывода устанавливается последней записью MODER.
В Debug и Release на H743VI/H723ZG подтверждены 72
32-битных обращения и сохранность соседних битов.
[Регистры GPIO, RM0433](https://www.st.com/resource/en/reference_manual/dm00314099-stm32h742-stm32h743-753-and-stm32h750-value-line-advanced-arm-based-32-bit-mcus-stmicroelectronics.pdf#page=540).

## Char и расхождение mPARM

Проверены передача элемента строки с вычисляемым индексом
в параметр Char, присваивание результата функции Char с двумя
целыми аргументами и XOR числового кода символа.
На трёх STM32 в Debug и Release прошли 4 608 проверок.
Проба mPARM с флагами `-SSA -O11111114` на H743 испортила
первый аргумент вызова с двумя явными приведениями к Byte.
Отличались 240 из 256 результатов этой операции.
Две остальные операции совпали на всех входах.
Расхождение зарегистрировано как D159.

RoketPas проходит прежнюю ошибку результата Char
и операцию XOR. Текущая диагностика `MP016` находится в
`GPS/uNMEA.mpas:149`, при чтении элемента Char-буфера
внутри цикла. Все 671 регрессионный тест прошёл.
Aero15t Release по-прежнему занимает 70 081 байт
и побайтно совпадает с утренней сборкой.

## Воспроизведение

~~~powershell
$env:PYTHONPATH='.;tests;tmp/testdeps'
$base='build/h743-full-checkpoint/RFGrountH743/source-verified'
$ext=@()
foreach ($name in 'uLibProc','uParameterRecords','uParameterTransport','uParameterRead','uParameterSave','uTelemetrySnapshot') {
    $ext += @('--unit',"$base/$name.mpas")
}
python apc.py build "$base/RFGrountH743.mppar" @ext --fix h743-legacy-clock-startup --fix h743-legacy-double-types --fix h743-legacy-libproc-math --library clock-hse25-h743 --library systick-h7 --library uart-dma-registers-h7 --library delay-hse25-h7 --library nvic-h743 --library gpio-h7 --profile release --output build/h743-full-checkpoint/RFGrountH743/full-release
python tests/run_char_calls_and_indexes.py
python tests/run_h7_gpio_digital.py
python -m unittest discover -s tests -q
~~~

Проверка Reset использует функцию `observe` в
`tests/run_h743_legacy_clock_startup.py` с
`image_name='RFGrountH743'`, `mode=2`,
`failure=None` и `stop_at='UUSBCDCH743_$$_USBCDCINIT'`.
Журналы `reset-until-usb.json` сохранены рядом с обоими образами.
