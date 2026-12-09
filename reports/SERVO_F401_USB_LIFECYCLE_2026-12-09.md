# ServoEEPROM F401 · интегральная проверка USB CDC

Полная ServoEEPROM для STM32F401CC собрана из проверенной копии. В Release на 152 байта меньше ранее проверенного на плате образа ARM Pascal и на 3 023 байта (11,0 %) меньше контрольного BIN mPARM размером 27 440 байтов.

| Профиль | Предыдущий BIN, Б | Текущий BIN, Б | Статическая RAM, Б |
|---|---:|---:|---:|
| Debug | 37 857 | 37 741 | 2 040 |
| Release | 24 569 | 24 417 | 2 036 |

- Debug SHA-256 `37e438f326d4a29e607fc0ff783c39ef3ac99edd777c0ecc0548f1ade6ecb6a5`.
- Release SHA-256 `c94f3946ffda931269a304ca00df9497b7bee87c959c6c18f040d11205cf08de`.

Эмулятор исполняет Thumb-код из полных образов. Модель OTG FS задаёт события контроллера и содержимое RX FIFO. Оба профиля прошли 272 записи MMIO в последовательности от холодной инициализации USB до ответов приложения по bulk IN. Проверены USBRST, ENUM_DONE, дескриптор устройства 2DBC:0402, конфигурационный дескриптор длиной 67 байтов в двух пакетах, запись DAD до статусного IN, SET_CONFIGURATION, GET/SET_LINE_CODING и DTR/RTS. Команды `help` и `servo get` дали точные ответы. Для `servo get` проверены 1 150 и 1 850 мкс. Повторный USBRST очищает ожидающий IN-ответ и очередь RX. После повторной нумерации на новом адресе восстанавливаются настройки CDC и `help` снова отвечает. EEPROM и физическая линия USB в этом прогоне не задействованы. Появление COM20 и команды на плате относятся к Release 24 569 Б. [Предыдущая аппаратная проверка](SERVO_F401_COMPILER_REGRESSION_2026-12-09.md)

## Деактивация при SET_CONFIGURATION(0)

Отдельная проба отправляет обычный SET_CONFIGURATION(0), оставив одновременно начатый EP1 IN и готовый к приёму EP1 OUT. В обоих профилях ARM Pascal записывает SNAK вместе с EPDIS для IN, выключает OUT без глобального OUT NAK и ставит статусный IN без сброса Tx FIFO1. После статуса в модели остаются 44 байта (41 байт предыдущего ответа и три байта выравнивания FIFO). RM0368 задаёт последовательности INEPNE и EPDISD для IN, GONAKEFF и EPDISD для OUT, а для активного IN также очистку соответствующей Tx FIFO. Наблюдение по реальной шине при повторной конфигурации пока отсутствует. [RM0368, OUT](https://www.st.com/resource/en/reference_manual/dm00096844-stm32f401xb-c-and-stm32f401xd-e-advanced-arm-based-32-bit-mcus-stmicroelectronics.pdf#page=789) · [RM0368, IN](https://www.st.com/resource/en/reference_manual/DM00096844.pdf#page=796)

Архив mPARM ServoEEPROM.lst (SHA-256 `a9c92f39c57e1dd9833b17e3e8c9cdfdc424121d8ab85f6d91905a21a227cfe1`) показывает другую упрощённую деактивацию. В `USB_OTG_EPDeactivate` по `0x2014–0x2022` значение в регистре управления заменяется нулём, затем по `0x2024–0x203A` снимается маска прерывания. В пределах этой процедуры нет ожидания NAK/EPDISD и сброса Tx FIFO. Статус старой прошивки на плате при таком переходе остаётся открытым.

Общий набор из 548 тестов прошёл.

## Воспроизведение

```powershell
$env:PYTHONPATH='.;tests;tmp/testdeps'
python -c "import build_servo_f401_usb as servo; servo.WORK = servo.ROOT / 'build/servo-f401-usb-lifecycle'; servo.build('debug'); servo.build('release')"
python tests/run_servo_f401_usb_lifecycle.py
python tests/run_servo_f401_usb_lifecycle.py --audit-active-deconfiguration
```

[Комплектный тест CDC](../tests/run_servo_f401_usb_lifecycle.py)
