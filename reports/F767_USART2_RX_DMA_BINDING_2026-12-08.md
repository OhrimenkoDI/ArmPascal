# Привязка буфера USART2 RX DMA на F767ZI

Опция `uart2-rx-dma-f767` сохраняет `UART2ResiveBuf` в штатном некэшируемом диапазоне DTCM `0x2000EC82..0x2000ED03`. Адаптер принимает одну привязку в `uUSART2DMA.USART2DMAinit`, проверяет нулевую нижнюю границу, 130 байт массива и 128 байтовых передач. При старте все 130 байт обнуляются до входа в Pascal. Соседняя фиксированная запись MainVar занимает свой диапазон `0x2000F000..0x2000F0EF`. [Нативный образ и аппаратные требования](F767_USART2_RX_DMA_2026-12-08.md)

Перед программированием проверяются тактирование DMA1 и DTCM, `EN=0`, источник `USART2_RDR`, канал 4, круговой режим, инкремент памяти, направление и байтовая ширина. Запись регистра `M0AR` по `0x40026094` предшествует `NDTR` по `0x4002608C`. Исходник обнуляет оба индекса после записи пары. Затем адаптер проверяет адрес и счётчик чтением регистров, выполняет `DMB` и устанавливает `EN`. Чтение `NDTR` ограничено полем NDT[15:0]. [RM0410, DMA stream configuration](https://www.st.com/resource/en/reference_manual/rm0410-stm32f76xxx-and-stm32f77xxx-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=265)

В каждой из сборок Debug и Release эмулятор подтвердил восемь значений, 130 байтовых записей обнуления RX и 60 четырёхбайтовых записей обнуления MainVar. Контрольные байты снаружи обоих диапазонов сохранились. Порядок пяти завершающих записей совпал с нативным образцом. При активном потоке, отключённых часах, неверных ширине, канале, периферийном адресе или FIFO запись пары отклонялась. При подмене адреса после записи пары `EN` не устанавливался. Прошли 290 тестов адаптера. [ARM Debug/Release](f767-uart2-rx-dma-probe.json)

Полный импорт GOZ-Window с `systick-f767` и `uart2-rx-dma-f767` проходит привязку USART2 DMA и доходит до `st:^string[1]` в `Ethernet/uEtherFun.mpas:72` с `MP016`. Плата и передача данных DMA в этом этапе не проверялись. Очистка событийных флагов из D54 остаётся самостоятельным вопросом совместимости.

```powershell
$env:PYTHONPATH='.;tmp/testdeps'
python -m unittest discover -s tests -p 'test_*.py'
python tests/run_f767_uart2_rx_dma.py
python apc.py build legacy-snapshots/autonomy-20261206/GOZ-Window/GOZWindow.mppar --include-dir legacy-snapshots/include-dependencies/2a0aa9370b00a96b --profile release --output build/f767-uart2-rx-dma/goz-window --fix goz-window-ether-addresses --library systick-f767 --library uart2-rx-dma-f767
```
