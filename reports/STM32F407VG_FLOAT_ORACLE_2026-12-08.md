# Вещественная арифметика STM32F405RG и STM32F407VG

Для пробы ARM Pascal выбрана STM32F407VG. Контроллер линкера FPC использует 1 МиБ Flash и 128 КиБ SRAM1/SRAM2. CCM в карту пробы не включена. Таблица занимает 82 слота внешних прерываний. [DS8626, карта памяти](https://www.st.com/resource/en/datasheet/stm32f407vg.pdf#page=20) · [CMSIS, номера IRQ](https://raw.githubusercontent.com/STMicroelectronics/cmsis-device-f4/master/Include/stm32f407xx.h#L143-L151).

mPARM для F405RG и F407VG выполнил один и тот же исходник. Операнды загружаются в отдельной процедуре, поэтому результат умножения не сворачивается на этапе сборки. Оба штатных листинга показали VMUL.F32 для Real и вызов __Mul_DP для Extended. Оба BIN совпали побайтно. Все значения, включая точное 16 777 216 + 1 в Extended, проверены исполнением в модели Cortex-M4.

| ARM Pascal F407VG | Debug, Flash | Release, Flash | Real | Extended |
|---|---:|---:|---|---|
| Автоматический режим FPV4_S16 | 7 797 байт | 7 745 байт | VMUL.F32 | вызов float64_mul |
| Явный SOFT | 8 817 байт | 8 753 байта | вызов float32_mul | вызов float64_mul |

Все четыре образа дали те же числовые результаты. Сборка с FPV4_S16 включает CP10/CP11 и конфигурирует FPCCR. Разрешение аппаратной двойной точности для F407VG отклонено с TARGET003. Пробный профиль F407VG проверен напрямую через backend и остаётся вне списка целей CLI. Для F405RG сохранён эталон mPARM. Платы в этой проверке не использовались.

    python tests/run_f407vg_float_oracle.py

[Значения, размеры и SHA-256](f407vg-float-oracle.json).
