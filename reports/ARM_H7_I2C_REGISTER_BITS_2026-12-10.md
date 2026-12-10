# Регистры и битовые объявления I²C на STM32H7

Опция `i2c-registers-h7` добавляет 44 имени регистров
I²C1–I²C4 для STM32H743VI и STM32H723ZG. Объявление
`sbit at I2C1_CR1.B0` привязывается к управляющему биту
PE. Проверенные биты CR1 поддерживают чтение и запись.
Проверенные флаги ISR доступны для чтения. Присваивание
единицы биту ICR записывает маску, присваивание нуля
оставляет регистр без обращения. Для неизвестных битов
и недопустимых операций выдаётся диагностика.
[STM32H743 CMSIS](https://pigweed.googlesource.com/third_party/github/STMicroelectronics/cmsis_device_h7/+/834d18ff6b79e72e6ed93cc87a9f6b2d22e3340c/Include/stm32h743xx.h).
[STM32H723 CMSIS](https://pigweed.googlesource.com/third_party/github/STMicroelectronics/cmsis_device_h7/+/834d18ff6b79e72e6ed93cc87a9f6b2d22e3340c/Include/stm32h723xx.h).
[Документация I²C H723, RM0468](https://www.st.com/resource/en/reference_manual/rm0468-stm32h723733-stm32h725735-and-stm32h730-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf).

Совместно с `uart-dma-registers-h7` поддержаны назначения
`DMA1_S0PAR := @I2C1_RXDR` и явные объявления, которые
повторяют проверенные привязки битов DMA. Защита от тёзок
проверяет точное соответствие регистра и номера бита.
В 60 машинных обращениях проверены адреса всех четырёх
контроллеров, отдельные 32-битные чтения ISR, неизменность
соседних битов CR1 и FCR, одиночные записи ICR и запись
адресов RXDR/TXDR в PAR без чтения регистров данных.

Нейтральная проба mPARM для H743 `ClearNackProbe := 1`
выполнила чтение I2C1_ICR в 0x0800029A, ORR #16 и запись.
SHA-256 образа
`1e970e7ad5196a20adecc66f9a2a5b1cfb8368e0ebf8e506d7c8885447fcfbe1`.
ARM Pascal отправляет команду маской 0x10. Расхождение
записано в реестр под номером D157.

Копия RoketPas проходит объявления в `I2C/uI2C1DMA`.
Следующая диагностика фронтенда `MP017` находится в
`GPS/uNMEA.mpas:106` при использовании Char. Проверки
фронтенда и модели MMIO пройдены. Обмен по физической
шине I²C на H7 ещё предстоит проверить.

Все 670 регрессионных тестов прошли. Aero15t Release совпал с предыдущей сборкой побайтно и
занимает 70 081 байт. Повторно подтверждены 84 машинные
операции UART/DMA.

~~~powershell
$env:PYTHONPATH='.;tests;tmp/testdeps'
python tests/run_h7_i2c_registers.py
python tests/run_h7_uart_dma_registers.py
python -m unittest discover -s tests -q
~~~

Машинный журнал `build/h7-i2c-registers/machine.json`.
