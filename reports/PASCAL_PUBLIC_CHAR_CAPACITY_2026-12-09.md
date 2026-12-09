# Ёмкость Char-массива после объявления процедуры

Исправлен разбор секции интерфейса. Публичная константа остаётся
объявлением модуля, когда перед ней стоит заголовок процедуры.
Параметры `const` и константы внутри тел процедур проверяются в их
собственных областях видимости.

Из `array[SPI3LengthReceiveBuf+10] of Char` при
`SPI3LengthReceiveBuf=136` получается диапазон `0..146`.
Архивный листинг Aero15t показывает 147 байт для `SPI3ResiveBuf`.
Нейтральные ARM-образы обоих профилей подтвердили размер в `.bss`,
`SizeOf` и чтение записанных значений по индексам 0 и 146.

В полном списке Aero15t преобразованы 24 модуля. Объявление буфера
`SPI3ResiveBuf` прошло. Следующая диагностика `MP016` относится
к `@SPI3ResiveBuf[0]` в вызове `memcpy` по
`SPI/uSPI.mpas:42:30`. Полная линковка ещё впереди.

```powershell
$env:PYTHONPATH='.;tests;tmp/testdeps'
python tests/run_f767_public_char_capacity.py
python tests/audit_aero15t_frontend.py --peripherals
```

[Машинные результаты](../build/f767-public-char-capacity/results.json).
