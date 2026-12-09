# STM32F767ZI — двоичная точность архивных объявлений Aero15t

`aero15t-vector-real` проверяет SHA-256 исходного
`Libs/uLibProc.mpas`
`57b19e5247805c55fead80fa4733ab4c2d6fee622496b0fc8a59f393d30a7704`
и форму шести вхождений `Double`. Для `CosSinBetween2Vectors` и
`StatePoint` сохраняется фактический тип binary32. В исходном
листинге входные аргументы векторной процедуры занимают по четыре
байта. Нейтральная сборка mPARM с извлечёнными определениями подтвердила
четырёхбайтовые чтения и записи `VAR`, а также результат
`StatePoint` в одинарной точности.

В каждом профиле ARM Pascal совпали 1 856 векторных трасс, 192 пробы
корня и шесть результатов вызовов из Pascal. Сравнение учитывает FPSCR,
граничные числа и вызовы с общим адресом двух выходов. Для
`StatePoint` оба компилятора сгенерировали семь арифметических
инструкций `.F32`. Общая настройка `Extended` не менялась.

Контроль Aero15t преобразовал 16 модулей. Диагностика `MP040` теперь
в `Driver/uCANDriveDCPC.mpas:244:3`, в записи младшего байта
`MainDriveWord.STATUS_WORD`. Полная линковка Aero15t ещё впереди.

```powershell
$env:PYTHONPATH='.;tests;tmp/testdeps'
python tests/run_f767_aero_vector_real.py
python tests/audit_aero15t_frontend.py --peripherals
```

Контрольные суммы, машинный код и результаты сохранены в
`build/aero15t-vector-real`.
