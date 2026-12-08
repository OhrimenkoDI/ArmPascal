# Вещественная арифметика STM32F405RG и STM32F407VG

Для пробы ARM Pascal выбрана STM32F407VG. Контроллер линкера FPC использует 1 МиБ Flash и 128 КиБ SRAM1/SRAM2. CCM в карту пробы не включена. Таблица занимает 82 слота внешних прерываний. [DS8626, карта памяти](https://www.st.com/resource/en/datasheet/stm32f407vg.pdf#page=20) · [CMSIS, номера IRQ](https://raw.githubusercontent.com/STMicroelectronics/cmsis-device-f4/master/Include/stm32f407xx.h#L143-L151).

mPARM для F405RG и F407VG выполнил один и тот же исходник. Операнды загружаются в отдельной процедуре, поэтому результат умножения не сворачивается на этапе сборки. Оба штатных листинга показали VMUL.F32 для Real и вызов __Mul_DP для Extended. Оба BIN совпали побайтно. Все значения, включая точное 16 777 216 + 1 в Extended, проверены исполнением в модели Cortex-M4.

| ARM Pascal F407VG | Debug, Flash | Release, Flash | Real | Extended |
|---|---:|---:|---|---|
| Автоматический режим FPV4_S16 | 7 797 байт | 7 745 байт | VMUL.F32 | вызов float64_mul |
| Явный SOFT | 8 817 байт | 8 753 байта | вызов float32_mul | вызов float64_mul |

Все четыре образа дали те же числовые результаты. Сборка с FPV4_S16 включает CP10/CP11 и конфигурирует FPCCR. Разрешение аппаратной двойной точности для F407VG отклонено с TARGET003. Профиль STM32F407VG доступен в CLI и выбирается из поля `Name` в `.mppar`. В пробе с mPARM подтверждены флаги `ARM`, `ARM_M4`, `STM32`, `STM32F4XX`, `STM32F407VG`. Для F405RG сохранён эталон mPARM. Платы в этой проверке не использовались.

В таблице ARM Pascal слот IRQ 79 содержит ноль, IRQ 81 указывает на обработчик. В эталоне mPARM оба слота указывали на обработчик по умолчанию. [CMSIS F407xx](https://raw.githubusercontent.com/STMicroelectronics/cmsis-device-f4/master/Include/stm32f407xx.h#L143-L151).

В отдельной пробе проверены шесть адресов GPIOA/B/C по определениям mPARM. На GPIOA совпали 45 значений и 71 обращение к регистрам в обоих профилях ARM Pascal и в mPARM. [Проба GPIO](f407vg-gpio-probe.json). Общий набор на семи профилях выполнил 84 сборки и запуска. [Общая регрессия](target-tests-20261208-f407vg.json).

    python tests/run_f407vg_float_oracle.py
    python tests/run_f407vg_gpio.py
    python tests/run_targets.py --report reports/target-tests-20261208-f407vg.json

[Значения, размеры и SHA-256](f407vg-float-oracle.json).
