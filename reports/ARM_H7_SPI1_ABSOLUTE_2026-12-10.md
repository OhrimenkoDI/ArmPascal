# Прямые обращения к регистрам SPI1 на STM32H7

На STM32H743VI и STM32H723ZG декларации absolute; volatile; sfr
для SPI1_TXDR (0x40013020) и SPI1_RXDR (0x40013030) теперь
принимают Byte, Word и DWord. Для SPI1_I2SCFGR (0x40013050)
проверена 32-битная форма. Такое разделение соответствует режимам
доступа к FIFO и регистру конфигурации.
[RM0433, глава SPI](https://www.st.com/resource/en/reference_manual/dm00314099-stm32h742-stm32h743-753-and-stm32h750-value-line-advanced-arm-based-32-bit-mcus-stmicroelectronics.pdf#page=2229)
[RM0468, раздел 55.11](https://www.st.com/resource/en/reference_manual/dm00603761.pdf#page=57)

В ARM-эмуляторе прошли четыре образа Debug/Release. В каждом проверены
девять обращений SPI1, включая запись конфигурации и повторное
байтовое чтение RXDR с новым значением, а также восемь прежних
обращений DMA/DMAMUX. Чтения и записи FIFO имели заданные размеры
1, 2 и 4 байта. Диагностика MP005 подтверждена для смещённого
адреса, зарезервированной ячейки, массива поверх FIFO и 16-битной
декларации I2SCFGR.

Все 685 регрессионных тестов прошли. Release RFGrountH743
(58 929 байт) и Aero15t (70 081 байт) совпали с контрольными
образами побайтно. Фронтенд RoketPas в Debug и Release прошёл
объявления uFlashW25Q64 и дошёл до строкового результата
GPXFixedText(value: Extended; decimals: Byte): string[24]
в GPS/uGPSLogGPX.mpas:117. Полный образ RoketPas ещё в работе.

~~~powershell
$env:PYTHONPATH='.;tests;tmp/testdeps'
python tests/run_h7_dma_sfr.py
python -m unittest discover -s tests -q
~~~

Машинный журнал build/h7-dma-sfr/results.json.
