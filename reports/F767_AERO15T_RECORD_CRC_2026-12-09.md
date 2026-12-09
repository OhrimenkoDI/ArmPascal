# CRC записи DTCM Aero15t

ARM Pascal допускает передачу адреса первого элемента начального
Char-поля в `crc161`, если известна раскладка публичной записи DTCM,
сигнатура `^Byte, Word` и статическое выражение `SizeOf` этой записи
за вычетом двух байтов конечного поля CRC. В `uMasterModel` добавлен
прямой импорт исходного `uCRC16`. Архивный файл библиотеки EMCL при
сборке ARM Pascal не требуется.

mPARM загружает 562 в R1 по `0x0800683E` и адрес
`0x2000F0E8` в R0 перед вызовом на `0x08006844`. В новых
машинных образах Debug и Release точка входа `crc161` наблюдает
тот же адрес и размер. Результат совпал с независимым побитовым
расчётом и записан одним Word по `0x2000F31A`. Неверный индекс,
тип записи и количество исключаемых байтов отклонены.

Контроль Aero15t проходит 26 модулей. Диагностика строки 221
`uMasterModel` снята. Следующая остановка `MP022` находится
в `Model/uMasterModel.mpas:149:26` на вложенном бите
`SafStatus2.16` в условии. Полная линковка остаётся впереди.

```powershell
$env:PYTHONPATH='.;tests;tmp/testdeps'
python tests/run_aero15t_dtcm_profile.py
python tests/run_f767_byte_prefix.py
python tests/audit_aero15t_frontend.py --peripherals
```

[Результаты пробы DTCM](../build/aero15t-dtcm-profile/results.json).
