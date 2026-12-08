# Прямые записи буферов DMA1 в GozStend

Настройка Word-буферов и запуск TIM3 используют одну раскладку регистров DMA1. После проверок диапазона буфера, счётчика и EN выполняются 32-битные записи M0AR и NDTR. Сохранилась прежняя реакция на активный поток. Внутренние имена раскладки зарезервированы адаптером.

В обоих профилях из процедуры настройки убраны два места вызова. Полный код сократился на 12 байтов. Release занимает 19 033 байта, на 583 байта (3,0%) меньше проверенной сборки mPARM. Debug занимает 27 749 байтов. Статическая RAM составляет 6 328 байт.

Инициализация TIM3 в ARM-эмуляторе сократилась с 8 738 до 8 714 инструкций Release и с 13 518 до 13 494 Debug. Совпали полные трассы запуска TIM3/DMA1, проверки PWM, ADXL345 и телеметрии. Повторены 30 сценариев буферов и 72 сценария запуска на F401CC/RC/RE, две пробы mPARM и диагностика прямого обращения к внутренней раскладке. Прошли 350 Python-тестов.

Текущая сборка на плате не запускалась. [Замеры, хеши и сводка проб](goz-f401-direct-dma1-buffers-20261209.json)

Воспроизведение из корня проекта в PowerShell.

    $env:PYTHONPATH='.;tests;tmp/testdeps'
    python tests/run_dma1_buffers.py --probes-only --output build/f401-direct-dma1-buffers/probes --report build/f401-direct-dma1-buffers/buffer-results.json
    python tests/run_dma1_start.py --probes-only --output build/f401-direct-dma1-buffers/start-probes --report build/f401-direct-dma1-buffers/start-results.json
    python tests/run_goz_f401_pwm_scales.py --output build/f401-direct-dma1-buffers/goz-f401 --report build/f401-direct-dma1-buffers/goz-regression.json
