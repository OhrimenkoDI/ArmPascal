# Примеры WeAct Studio на чистом ArmPascal

Проверены примеры в `WeActStudio.STM32G0xxC0xxCoreBoard/Examples` и
`MiniSTM32H7xx/SDK/HAL`. Всего 25 проектов Keil. Каталоги SDK использованы
как справочная база, сборки и изменения находятся в ArmPascal.

| Цель | Готовые нативные проекты | Остальные проекты |
|---|---|---|
| STM32C011F6, STM32G030F6 и STM32G031F8 | `01-RTC` для каждой из трёх плат | — |
| STM32H743VI | `01-GPIO`, `02-ExtMem_Boot`, `03-LCD_Test`, `07-ADC_Test`, `09-PWR_Test`, `10-FLASH_EraseProgram`, `11-ExtMem_Boot_USB` | `04-SD_Test`, `05-DCMI_UVC`, `06-SPIFlash_Test`, `08-DCMI2LCD` |
| STM32H750VB | `01-GPIO`, `02-ExtMem_Boot`, `03-LCD_Test`, `07-ADC_Test`, `09-PWR_Test`, `11-ExtMem_Boot_USB` | Те же четыре примера и `10-FLASH_EraseProgram` |

На обеих платах `11-ExtMem_Boot_USB` собран из ArmPascal и проверен в модели
USB и QSPI. Для `06-SPIFlash_Test` готов драйвер W25Qxx по SPI1. USB Mass
Storage в этом примере ещё требуется. [Проверки USB и SPI NOR](WEACT_USB_HID_AND_SPI_NOR_2026-12-11.md)

Порты компилируют Pascal, RTL и штатный модуль ARM-старта. Карты линковки
не содержат HAL на C, libc или архивов SDK. LCD использует зафиксированные
Pascal-массивы ресурсов с SHA-256 исходных данных. Для сборки LCD не нужны
файлы C или заголовки из SDK. Требуется перенести USB Mass Storage, SDMMC и камеру.

Нативные RTC-примеры разделяют Pascal-модули RTC, USART и GPIO. Адрес стека
и размер памяти берутся из профиля конкретного чипа. Для H750VB линкер
ограничивает внутреннюю Flash 128 КиБ. Проект SDK `10-FLASH_EraseProgram`
адресует сектора 2–6, которые находятся за этим пределом. Для H750VB его
сборка отклоняется с диагностикой до запуска компилятора.

## Настройки в Notepad++

В **Plugins → ArmPascal → Workspace → WeAct examples** сначала выбирается
контроллер и пример. От выбранного проекта зависят профиль памяти, сборка
и идентификация при записи. Когда H743 и H750 работают с общим исходником,
команда Build из редактора сохраняет выбранную в Workspace цель.

| Пример | Настройка | Значения по умолчанию |
|---|---|---|
| `03-LCD_Test` на H743 и H750 | **Settings → Clock Configuration** | HSE 25 МГц, PLL1 M=5/N=160/P=2, CPU 400, AHB 200, APB 100 МГц, RTC от LSE |
| `01-RTC` на C011/G030/G031 | **Settings → RTC clock** | LSE 32,768 кГц, предделители 127/255. Для LSI 32 кГц выбираются 127/249 |
| `07-ADC_Test` на H743 и H750 | Фиксированный профиль | HSE 25 МГц, CPU 240, AHB 120, APB 60 МГц. ADC3 37,5 МГц на Rev V и 25 МГц на ранних ревизиях |
| `11-ExtMem_Boot_USB` на H743 и H750 | Фиксированный профиль | HSE 25 МГц, PLL1 M=5/N=96/P=2, CPU 240, AHB 120, APB 60 МГц, HSI48 с CRS для USB, LSE для RTC |

Для RTC частота CPU фиксирована на 48 МГц от HSI у C011 и на 64 МГц от HSI
через PLL у G030 и G031. ADC сохраняет порядок каналов PC2, VREFINT,
температура, VBAT и вычисления SDK. Его периферийные частоты ограничены
отдельно, поэтому окно изменения PLL для LCD к ADC не применяется.

Проверены настройки HSE 8 МГц и HSI на 240 МГц в окне PLL для обеих целей
LCD, а также передача настроек в ARM-сборку. Плата для физической проверки
ADC, USB и частоты LSI в этом сеансе не программировалась. Проверки в модели
ARM охватывают GPIO/RNG, запуск H750 из QSPI, RTC/UART, оба входа RTC,
ADC3 и вычисление показаний. На подключённой STM32H743 чтение RCC по SWD
на 100 кГц подтвердило `RCC_CFGR=0x1B`, `RCC_PLLCKSELR=0x5052`,
`RCC_PLL1DIVR=0x0101004F` и делители шин `0x48/0x440/0x40`.
При HSE 25 МГц эта конфигурация даёт CPU 400, AHB 200 и APB 100 МГц.
Подключённый ST-Link отличается от сохранённого для LCD-теста.
Локальный коммит заблокирован запретом записи `.git/index.lock`.

```powershell
python tools/build_weact_core_pascal.py all
python tools/build_mini_h743_pascal.py 07-ADC_Test --target STM32H750VB --profile release
python tests/check_weact_core_pascal.py
python tests/check_mini_h7_adc.py
python notepadpp-arm-pascal/test_mini_h743.py --notepad build/notepadpp-plugin/portable/notepad++.exe
```
