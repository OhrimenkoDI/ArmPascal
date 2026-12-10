# STM32H743VI. ArcTan2 и Position в uLibProc

Копии RFGrountH743 и RoketPas используют один и тот же `uLibProc`
с SHA-256 `5aed09fa53112297f069eab7aeac2df7c7999ed8567c20e84220a72b4214c71b`.
Опция `h743-legacy-libproc-math` проверяет исходный файл и две сигнатуры.
Она подключает проверенный ARM-код вычисления угла в binary32 и
явно сравнивает прочитанный байт строки с кодом `Char`.
Наблюдаемый порядок чтения аргументов `ArcTan2(Dy, Dx)` — `Dx`, затем
`Dy`. Опция рассчитана на STM32H743VI с аппаратным FPU.

Правки `Double` в двух архивных сигнатурах применяются до
обработки типов и сохраняют расположение токенов. Преобразование
сравнения добавляется позже, при трансляции выражений.
Обе опции прошли совместную проверку.

В эмуляции Cortex-M7 прошли по 7552 случая `ArcTan2` и восемь
проверок `Position` в Debug и Release. Трассы углов побайтно совпали.
В 64 обычных случаях максимальная погрешность относительно
`math.atan2` составила 1,982·10⁻⁷ радиана. В `Position` проверены
байты 0, 128, 255, границы поиска и возврат −1. Физических
испытаний H743 на этом этапе не было. Особые случаи угла
проверены на совпадение между профилями ARM Pascal.

Полная сборка RFGrountH743 проходит `uLibProc`. Следующая
остановка — `memset(^byte(@ParameterRecords), 0, sizeof(ParameterRecords))`
в `uParameterRecords.mpas:84`. У RoketPas последней подтверждённой
остановкой остаётся импортированный `tQuaternion` в `uMainVar.mpas:42`.
Все 645 регрессионных тестов прошли. Контрольный Aero15t Release
занимает 70 081 байт и побайтно совпадает с предыдущим образом.
SHA-256 `f0fde622cadaa20efaedd30e7033a6f74555837b85087f212981af2675f337c4`.

~~~powershell
$env:PYTHONPATH='.;tests;tmp/testdeps'
$base='build/h743-full-checkpoint/RFGrountH743/source-verified'
python tests/run_h743_libproc_math.py "$base/uLibProc.mpas"
python -m unittest discover -s tests -q
~~~

Машинный журнал `build/h743-libproc-math/machine.json`.
