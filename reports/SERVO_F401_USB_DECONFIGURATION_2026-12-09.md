# ServoEEPROM F401 · завершение передачи при смене USB-конфигурации

В проверенном кандидате ARM Pascal переводит активные CDC EP1 IN/OUT в NAK, дожидается подтверждений контроллера и отключает оба направления. Статус EP0 отправляется после EPDISD и очистки Tx FIFO1. Основной цикл продолжает читать общий RX FIFO во время ожидания GONAKEFF. При отсутствии подтверждений в пределах 100 проходов драйвер программно отключает USB. Обычный USBRST сбрасывает незавершённый переход. [Исходное расхождение](SERVO_F401_USB_LIFECYCLE_2026-12-09.md#деактивация-при-set_configuration0) · [RM0368, OUT](https://www.st.com/resource/en/reference_manual/dm00096844-stm32f401xb-c-and-stm32f401xd-e-advanced-arm-based-32-bit-mcus-stmicroelectronics.pdf#page=789) · [RM0368, IN](https://www.st.com/resource/en/reference_manual/DM00096844.pdf#page=796)

Оба полных образа прошли холодную нумерацию и повторную нумерацию, запросы CDC и команды `help` и `servo get` за 270 записей MMIO на образ. В отдельных сценариях модель подаёт NAK и EPDISD в разном порядке, оставляет ответ в Tx FIFO1 до смены конфигурации, завершает старый IN естественным образом до NAK, заменяет запрос новым SETUP, подаёт USBRST во время отключения и задерживает подтверждения до таймаута. После штатной деактивации Tx FIFO1 пуста, следующая конфигурация снова передаёт `help`. События контроллера подаются моделью. Положительный обмен на физической шине проверен отдельно. Порядок событий при принудительном SET_CONFIGURATION(0) проверен в эмуляторе. [Стенд эмуляции](../tests/run_servo_f401_usb_lifecycle.py)

| Профиль | Предыдущий BIN, Б | Кандидат, Б | Статическая RAM, Б |
|---|---:|---:|---:|
| Debug | 37 741 | 38 905 | 2 052 |
| Release | 24 417 | 25 137 | 2 048 |

Release вырос на 720 Б и занимает на 2 303 Б меньше BIN mPARM размером 27 440 Б. Статистика компилятора показывает 236 Б у USBF401PollBulkStop, 144 Б у USBF401BeginBulkStop, 100 Б у CompleteConfiguration и 92 Б у PollConfiguration.

- Debug SHA-256 `054eb93896036d8ab6a7b0a4bf5f07d4f99480d34089c50ec32a684238cc3509`.
- Release SHA-256 `61131e9ff510586b66e53c296adc8f989f99cb6300517156b092a01807f6d3d9`.

Общий набор из 548 тестов прошёл.

## Проверка на физической F401

Пользователь подтвердил отключение платы от стенда до запуска ServoEEPROM.
Два полных чтения Flash совпали, их начало совпало с подписанным GozStend.
Записан проверенный Release ServoEEPROM 25 137 байт. Два независимых чтения
прошитого диапазона совпали с BIN. После системного сброса Windows
зарегистрировала COM20 с VID:PID 2DBC:0402. Команды help и servo get вернули
ожидаемые ответы до и после диагностического чтения SWD. CFSR, HFSR и счётчик
ошибок USB равны нулю. Команды изменения ШИМ не отправлялись.

После проверки восстановлены все 256 КиБ прежней Flash. Два полных чтения
совпали с исходными резервными копиями. Подписанный GozStend оставлен на
F401. [Результаты аппаратной проверки](servo-f401-usb-orderly-bench-20261209.json)

## Воспроизведение

```powershell
$env:PYTHONPATH='.;tests;tmp/testdeps'
python -c "import build_servo_f401_usb as servo; servo.WORK = servo.ROOT / 'build/servo-f401-usb-orderly-final'; servo.build('debug'); servo.build('release')"
python tests/run_servo_f401_usb_lifecycle.py --build-root build/servo-f401-usb-orderly-final
python tests/run_servo_f401_usb_lifecycle.py --build-root build/servo-f401-usb-orderly-final --verify-orderly-deconfiguration
```
