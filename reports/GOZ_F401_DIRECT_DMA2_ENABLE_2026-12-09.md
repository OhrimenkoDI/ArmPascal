# Прямой опрос EN потоков DMA2 на STM32F401

Распознанный цикл ожидания EN читает известный CR5 или CR7 напрямую словом. Компилятор сохраняет отдельное чтение в каждой итерации. Проверка готовности постоянного потока 7 перед копированием также читает его CR непосредственно. При программировании потока с переменным номером остаётся проверяемый вызов.

## Результат с полным GozStend

| Профиль | Предыдущий BIN | Новый BIN | Экономия инструкций на отправку |
| --- | ---: | ---: | ---: |
| Release | 19 049 Б | 19 069 Б | 35 |
| Debug | 27 773 Б | 27 789 Б | 64 |

Release на 547 байт (2,8%) меньше проверенного BIN mPARM размером 19 616 байт. Статическая RAM составляет 6 340 байт. Статистика сборки показала исчезновение четырёх мест вызова функции чтения EN из инициализации, ожидания и проверки перед копированием. Для 130 байтов выровненной SRAM Release выполнил 481 инструкцию. Инициализация USART1/DMA2 сохранила все 147 событий и сократилась с 4 039 до 4 007 инструкций.

- 12 ARM-образов проверили обычное состояние и три итерации ожидания активного потока по точной MMIO-трассе STM32F401CC/RC/RE. Сохранилась остановка перед конфигурацией активного потока. Пройдены 11 проверок отклонения неподдерживаемого исходника.
- Прошли 84 сценария запуска, 60 сценариев подготовки, полные регрессии GozStend и 96 вариантов отправки из SRAM и Flash. Данные, контрольные байты, ширина и порядок транзакций и барьеры совпали. Прошли 347 Python-тестов.
- Инструкции измерены в ARM-эмуляторе. Последняя сборка на плате не запускалась. [Замеры и SHA-256](goz-f401-direct-dma2-enable-20261209.json)

Воспроизведение из корня проекта в PowerShell.

    $env:PYTHONPATH='.;tests;tmp/testdeps'
    python tests/run_dma_config.py --probes-only --output build/f401-direct-dma2-enable/recheck --report build/f401-direct-dma2-enable/config-cli-results.json
    python tests/run_dma_start.py --probes-only --output build/f401-direct-dma2-enable/start --report build/f401-direct-dma2-enable/start-results.json
    python tests/run_goz_f401_pwm_scales.py --output build/f401-direct-dma2-enable/goz-f401 --report build/f401-direct-dma2-enable/goz-regression.json
    python tests/run_dma_start.py --compare-goz build/f401-dma2-align/goz-f401 build/f401-direct-dma2-enable/goz-f401 --aligned-copy --report build/f401-direct-dma2-enable/goz-tx-results.json
