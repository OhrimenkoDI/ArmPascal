# USB CDC ServoEEPROM на STM32F401

Проверен штатный образ ServoEEPROM из `C:\Project\2026-STM\ServoEEPROM`. Копии BIN и HEX сохранены под `build/servo-eeprom-usb-bench`. После разбора Intel HEX все 27 440 байт диапазона с `0x08000000` совпали с BIN. Цель `STM32F401CC` указана в `ServoEEPROM.mppar`. Это контрольный образ для отладки аппаратного USB и будущей сборки ARM Pascal.

До записи два полных чтения Flash совпали с сохранённой копией. Записаны начальные два сектора. После записи два чтения совпали с ожидаемым образом и хвостом исходной Flash. Выполнен сброс.

Windows обнаружила USB CDC как **COM20**, с `VID:PID 2DBC:0402`. Это пара из `USBdsc.mpas`. До записи Windows не показывала ни одного последовательного порта. На плате оставлен ServoEEPROM. [Результаты записи и перечисления](servo-eeprom-usb-bench.json)
