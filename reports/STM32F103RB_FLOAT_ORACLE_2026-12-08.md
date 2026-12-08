# Программная вещественная арифметика STM32F103RB

Для профиля STM32F103RB (Cortex-M3) использованы 128 КиБ Flash, 20 КиБ SRAM и 43 внешних вектора. Backend линковал образ по штатному селектору FPC STM32F103XB с компактной RTL ARMv7-M в режиме SOFT. [Параметры ST](https://www.st.com/resource/en/datasheet/stm32f103rb.pdf) · [Номера внешних прерываний CMSIS](https://raw.githubusercontent.com/STMicroelectronics/cmsis-device-f1/master/Include/stm32f103xb.h#L75-L118).

Одна и та же проба на точных двоичных дробях прошла в mPARM и ARM Pascal Debug/Release в эмуляторе Cortex-M3. В обеих сборках ARM Pascal дизассемблер показывает вызовы float32_mul и float64_mul. В машинном коде нет проверяемых FPU-инструкций и настройки CPACR/FPCCR. Размеры Real и Extended составили 4 и 8 байт. При сложении 16 777 216 и 1 точность Extended сохранила единицу.

| Образ ARM Pascal | Flash, байт | Статическая RAM, байт |
|---|---:|---:|
| Debug | 8 605 | 576 |
| Release | 8 553 | 576 |

Отдельная проба mPARM подтвердила флаги ARM, ARM_M3, STM32, STM32F1XX и STM32F103RB. Имена STM32F103 и STM32F103XB не определены. STM32F103XB здесь является селектором линковщика FPC.

Числовая проверка использует точные сравнения. В предварительной пробе установленный mPARM для этой цели принял DWord(Extended), а FPC отклонил такое преобразование. Для текущей проверки исходники обоих компиляторов совпадают побайтно.

Профиль доступен по `--target STM32F103RB` и выбирается из поля `Name` в `.mppar`. В отчёте сборки сохраняется имя STM32F103RB, при линковке FPC получает селектор STM32F103XB. Оба образа проверены с начальным SP `0x20005000` и вектором USB wake-up в слоте IRQ 42. Запрос `--fpu hardware` и директива `FPUTYPE VFPV3_D16` отклонены с TARGET003.

Сборки и эмуляция выполнялись для вычислительного ядра. Настройка частот и поддержка GPIO, DMA и USB F103 остаются отдельными этапами. Именованные привязки битов GPIO отклоняются с MP022/GPIO001 до проверки карты регистров F1. [Общая регрессия](target-tests-20261208-f103rb.json).

    python tests/run_f103rb_float_oracle.py
    python tests/run_fpu_modes.py

[Значения, флаги и SHA-256 образов и листингов](f103rb-float-oracle.json).
