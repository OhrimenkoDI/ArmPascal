# Два 32-битных слова для групповой настройки DMA1

Адаптер передаёт части упакованной группы двумя LongWord. Одиночная операция использует тот же помощник. Вызовы с QWord и отдельной битовой операцией сохраняются в библиотеке для прежних интерфейсов. В полной сборке GozStend статистика вызовов и дизассемблирование подтвердили, что группа больше не вызывает помощник сдвига QWord.

| Профиль | Предыдущий BIN | Новый BIN | Инициализация TIM3 до | Инициализация TIM3 сейчас |
| --- | ---: | ---: | ---: | ---: |
| Release | 19 133 Б | 19 053 Б | 5 879 инструкций | 5 605 инструкций |
| Debug | 27 961 Б | 27 809 Б | 10 182 инструкции | 9 817 инструкций |

Статическая RAM составляет 6 328 байт. Release занимает на 563 байта (2,9%) меньше BIN mPARM размером 19 616 байт. По сравнению с исходной групповой настройкой на 8 714 инструкций ARM-эмулятора инициализация Release сократилась на 35,7% при росте Flash на 20 байтов.

Сохранены адреса, ширина, порядок и значения всех обращений, проверка EN перед каждой записью и барьеры запуска. Прошли 24 сценария настройки и 72 сценария запуска STM32F401CC/RC/RE, две пробы mPARM, полные регрессии GozStend и 354 Python-теста. Проверен отказ при прямом вызове внутреннего помощника из импортируемого исходника.

Текущая сборка на плате не запускалась. [Замеры и SHA-256](goz-f401-dma1-packed-words-20261209.json)

Воспроизведение из корня проекта в PowerShell.

    $env:PYTHONPATH='.;tests;tmp/testdeps'
    python tests/run_dma1_config.py --probes-only --output build/f401-dma1-packed-words/probes --report build/f401-dma1-packed-words/probe-results.json
    python tests/run_dma1_start.py --probes-only --output build/f401-dma1-packed-words/start-probes --report build/f401-dma1-packed-words/start-results.json
    python tests/run_goz_f401_pwm_scales.py --output build/f401-dma1-packed-words/goz-f401 --report build/f401-dma1-packed-words/goz-regression.json
    python tests/run_goz_f401_tim3.py --compare-built build/f401-dma1-packed-direct/goz-f401 build/f401-dma1-packed-words/goz-f401 --comparison-report build/f401-dma1-packed-words/compare.json
