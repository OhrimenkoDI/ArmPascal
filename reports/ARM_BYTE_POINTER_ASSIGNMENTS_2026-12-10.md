# Присваивание указателю на Byte

Для локальной переменной `Cursor: ^Byte` поддержана форма
`Cursor := ^Byte(@Packet.Payload)`. Это представление
байтов существующего поля по его адресу. В Debug и Release
на H743VI, H723ZG, F767ZI и F401RC проверены 32 операции
с памятью. Указатель продвигается ровно на один байт.
Проба прочитала три байта, изменила один байт и подтвердила
сохранность двух соседних полей записи.

Для UART H7 добавлено имя статусного бита BUSY. Проба
UART4 проверяет 32-битное чтение ISR и выбор бита 16.
Проверены 88 машинных операций UART/DMA. RFGrountH743
проходит приведение указателя и чтение BUSY в `uCRSFProxy`.
Сборка доходит до `uCLI6:599–600`, где нужны имена
GPIOA_IDR и GPIOE_IDR. В строках 886–887 требуется
передача байта параметру Char.

Все 671 регрессионный тест прошёл. Aero15t Release
побайтно совпал с предыдущей сборкой и занимает
70 081 байт. Аппаратные проверки на этом этапе
выполнялись в эмуляторе ARM.

~~~powershell
$env:PYTHONPATH='.;tests;tmp/testdeps'
python tests/run_byte_pointer_assignments.py
python tests/run_h7_uart_dma_registers.py
python -m unittest discover -s tests -q
~~~

Машинные журналы `build/byte-pointer-assignments/machine.json`
и `build/h7-uart-dma-registers/machine.json`.
