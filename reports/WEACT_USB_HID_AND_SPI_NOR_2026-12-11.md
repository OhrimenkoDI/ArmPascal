# WeAct USB HID и SPI NOR на ArmPascal

## USB HID-загрузчик

`11-ExtMem_Boot_USB` собирается для STM32H743VI и STM32H750VB из общего
Pascal-исходника. В карте линковки присутствуют Pascal-модули USB, HID,
загрузчика и QSPI. Сборка использует собственный RTL и стартовый модуль ARM.

Загрузчик отвечает на команды WeAct HID, собирает блок из 16 отчётов по
64 байта и записывает его во внешнюю W25Qxx. W25Q64 и W25Q128 различаются
по ID. Размер чипа определяет предельный адрес записи и диапазон для
проверки вектора XIP. Ошибки QSPI возвращаются с кодом `FF`, запись
подтверждается кодом `03` после завершения операции.

В Notepad++ пример доступен в **Plugins → ArmPascal → Workspace → WeAct examples**.
В **Settings** показан фиксированный профиль по схеме SDK. HSE 25 МГц,
PLL1 M=5/N=96/P=2, CPU 240 МГц, AHB 120 МГц, APB 60 МГц, VOS2, LSE для RTC.
USB работает от HSI48 с автоматической подстройкой CRS по SOF контроллера
USB2. Сам загрузчик линкуется во внутреннюю Flash с `0x08000000`, приложение
запускается из QSPI с `0x90000000`. H750VB ограничен 128 КиБ внутренней Flash.

| Сборка на STM32H743VI | Flash, байт | Статическая RAM, байт |
|---|---:|---:|
| Эталон C, Debug (`-Og`) | 28 628 | 4 128 |
| ArmPascal, Debug | 27 249 | 1 892 |
| Эталон C, Release (`-O2`) | 28 872 | 4 128 |
| ArmPascal, Release | 17 753 | 1 888 |

Для H750VB сборки ArmPascal имеют те же размеры. В Release экономия Flash
составила 38,5%, статической RAM 54,3%. Оценка относится к итоговым
прошивкам с их реализациями USB и настройками компиляции. Стек и время
обновления на плате в этих замерах отсутствуют.

## Драйвер для `06-SPIFlash_Test`

`w25qxx_spi1.pas` реализует обмен с NOR на SPI1. SCK на PB3, MISO на PB4,
MOSI на PD7, CS на PD6. Режим SPI 0, PLL1Q с делителем 4. При частоте
PLL1Q 120 МГц, как в профиле SDK, частота SPI составляет 30 МГц.
Драйвер распознаёт ёмкость по JEDEC ID, стирает сектора по 4 КиБ,
делит запись по границам страниц, проверяет адреса и восстанавливает SPI
при тайм-ауте. Для полного примера ещё требуется USB Mass Storage с
двумя LUN и подключение драйвера к приложению.

## Результаты проверок

- 709 модульных тестов прошли.
- USB MMIO на Cortex-M7 прошёл в Debug и Release на обеих целях. Проверены
  делители RCC, регистры CRS, дескрипторы, фаза статуса EP0, отложенная установка адреса,
  HID SetReport, чтение версии, стирание и запись блока через модель QSPI.
- Регрессия `02-ExtMem_Boot`, QSPI и W25Qxx прошла в Debug и Release.
  Модель W25Qxx проверила W25Q64, W25Q128 и отказ для W25Q128 в старом режиме.
- SPI1 NOR прошёл в Debug и Release на обеих целях. Проверены размер доступа
  к регистрам, кадры, CS, разбиение записи, предел ёмкости и восстановление
  SPI после тайм-аута. Регрессия LCD SPI4/TIM1 прошла.
- В переносимом Notepad++ прошла сборка H743 по Alt+F9. Для H750 проверены
  выбор `11-ExtMem_Boot_USB`, отображение тактирования и сборка из Workspace.
- Windows видит подключённый ST-Link. Прошивка загрузчика и обмен с WeAct
  HID Flash на живой плате ещё не проверены.
- Локальный коммит заблокирован правами записи в `.git/index.lock`.

```powershell
python -m unittest discover -s tests -p 'test_*.py'
python tests/check_mini_h7_usb_boot.py
python tests/check_mini_h743_boot.py
python tests/check_mini_h743_qspi.py
python tests/check_mini_h743_w25qxx.py
python tests/check_mini_h7_spi_nor.py
python tests/check_mini_h743_lcd_transport.py
python tools/build_mini_h743_reference.py 11-ExtMem_Boot_USB --profile both
python notepadpp-arm-pascal/test_mini_h743.py --notepad build/notepadpp-plugin/portable/notepad++.exe
```

## Происхождение данных

Файлы из `MiniSTM32H7xx/SDK/HAL/STM32H743` служат эталоном протокола,
конфигурации платы и сравнения. Они не входят в нативную сборку.
Настройка CRS сверена с RM0433, раздел 9.

| Справочный файл | SHA-256 |
|---|---|
| `11-ExtMem_Boot_USB/Core/Src/main.c` | `debb38f391e59dbf0434ac74c70a3432160adb40f560474bf027661046bce7c8` |
| `11-ExtMem_Boot_USB/Core/Src/hid_bootloader.c` | `46cb29145c02eb4e1422e932c5ba489b60ad26b85b1c5f6e9a758c61c6d7916b` |
| `11-ExtMem_Boot_USB/USB_DEVICE/Target/usbd_conf.c` | `442b405beb587416dd9837820306398053a744a69cc9b1f973b6cf05be20e028` |
| `11-ExtMem_Boot_USB/USB_DEVICE/App/usbd_custom_hid_if.c` | `9ae00a089a307be0322d85f03611b52e8feb0ed29247e00931ed22c5e4758370` |
| `11-ExtMem_Boot_USB/USB_DEVICE/App/usbd_desc.c` | `289755542840c2a6fcfdc8d4bd3156ea22955cc682432072e55a22151c4b8ffd` |
| `06-SPIFlash_Test/Core/Src/spi.c` | `02e8f2ff0b8eb0459a9d77aa5c6af3db2d686e8a1bca57f17578ed87eb06efa4` |
| `06-SPIFlash_Test/Core/Inc/main.h` | `0c39db07f5a914f042d0b247092ecca67c901fb1a12455d93cd0667f4c36c6f3` |
| `06-SPIFlash_Test/Drivers/BSP/W25QXX/w25qxx.c` | `74c8245f22ad4a6f1f7bbb1a48e6199bf0f25cd3cc1fcac4ed1b4d1457c74753` |

[RM0433, Clock recovery system](https://www.st.com/resource/en/reference_manual/rm0433-stm32h742-stm32h743753-and-stm32h750-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=505)
