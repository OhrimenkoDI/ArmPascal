# Проверка Real и Extended для STM32H723ZG

Для пробы Cortex-M7 добавлен отдельный селектор линковщика FPC. Он размещает образ в 1 МиБ Flash с `0x08000000`, данные и стек — в гарантированных 128 КиБ AXI SRAM1 с `0x24000000`. Остальная AXI SRAM может быть переключена в ITCM. Проверены начальный SP `0x24020000`, 163 внешних слота, 26 зарезервированных нулей и последний слот TIM24. [Карта памяти и DP-FPU STM32H723ZG](https://www.st.com/resource/en/datasheet/stm32h723zg.pdf#page=21) · [Таблица векторов ST](https://raw.githubusercontent.com/STMicroelectronics/cmsis-device-h7/master/Source/Templates/gcc/startup_stm32h723xx.s#L140-L304).

| Режим | Debug, Flash | Release, Flash | Real | Extended |
|---|---:|---:|---|---|
| Аппаратный по умолчанию | 2 237 байт | 2 025 байт | `VMUL.F32` | `VMUL.F64` |
| SOFT | 11 617 байт | 11 565 байт | `float32_mul` | `float64_mul` |

Все четыре образа получили 27, 6 и 16 777 217. В аппаратных сборках по дизассемблированию проверены CPACR, FPCCR, DSB и ISB. Пробу инструкций VFPv3 исполняли на модели Cortex-A7 из-за ограничения `VMOV.F64` в модели Cortex-M7 Unicorn. Программные образы исполнялись на модели Cortex-M7. В установленном mPARM определения H723 отсутствуют. [Параметры образов и SHA-256](h723zg-float-oracle.json).

Цель `STM32H723ZG` доступна в обычном CLI и в поле устройства .mppar.
Debug собран из исходника, Release — из .mppar. Обе сборки проходят штатный
фронтенд и линковщик. В каждом из четырёх запусков модель подтвердила
последовательную запись 131 072 байт нулей в AXI SRAM1 до первого чтения.
Дизассемблирование подтвердило STRD и DSB. Профиль ядра сохраняет
конфигурацию питания платы. Физическую работу ECC и холодный старт
предстоит подтвердить на H723ZG. [Руководство RM0468](https://www.st.com/resource/en/reference_manual/rm0468-stm32h723733-stm32h725735-and-stm32h730-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=144) · [AN5342](https://www.st.com/content/st_com/en/technical-documents/an5342--how-to-use-error-correction-code-ecc-management-for-internal-memories-protection-on-stm32-mcus-stmicroelectronics_asset/chunk-001-topic-an5342-ecc-overview.html).

```sh
python fpc-arm/rebuild_toolchain.py
python tests/run_h723zg_float_oracle.py
```
