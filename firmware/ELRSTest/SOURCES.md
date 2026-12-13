# Происхождение исходников

Базовый каталог — `C:\Project\FlyLab`. Копии под `reference/` сохранены побайтно и исключены из сборки. Файлы исходных проектов открывались только для чтения.

| Файл относительно базового каталога | SHA-256 исходника и копии |
| --- | --- |
| `RoketPas/USART/uELRSTBS.mpas` | `90126521ecbec93957e5224e045b666c1a754dc2f1311910c199189188b5e404` |
| `RoketPas/USART/uCRSFDecodeLUT.mpas` | `03f30ff91a0e9f9a6a1f9de2390e24e34c683731ed93ba469a27ce2c7982bcf6` |
| `RoketPas/RoketPas.cfg` → `ELRSTest.cfg` | `2b654a9a3f4f7d459e77be4d712451c9e283c2cb40a42e8e1fa2807f0962b380` |
| `RFGrountH743/USB/uUSBCDCH743.mpas` | `f614b2f37931a21089dcfe2aa2be3ccabea99fa5d4a0c872f185f50125329cd2` |
| `RFGrountH743/USB/uUSBDescCDC.mpas` | `429f0fcdb17f100e4cb69ca0ea2a04197f643a78d2d5207e83ebac9c7aaf7df1` |

Рабочий `uELRSTBS.mpas` использует проверку CRC8/D5, разбор `0x16` и `0x14` и восстановление границ кадров из RoketPas. Таблица Q10 относится к прикладной упаковке `Protocol17`; для отображения обычных каналов используются непосредственно 11-битные значения. Рабочие `USB/` содержат драйвер и дескрипторы из RFGrountH743 с ограниченными ожиданиями запуска, неблокирующей отправкой bulk IN и идентификатором ELRS Test. Дескриптор устройства использует класс и подкласс `02/02` для автоматического выбора `Usbser.sys`. Управляющий IN на EP0 программируется на один пакет за раз по завершении предыдущего пакета.

Шаблон настроек проекта — `RoketPas/RoketPas.mppar` и `RoketPas/BuildRoketPas.cmd`. Тактирование PLL1 и шин перенесено из `RoketPas/uSystemInit.mpas`, расчёт SysTick — из `RFGrountH743/uTicks.mpas`. PLL2 и SDMMC для этого проекта не требуются. Модуль `uLPUART1RX.mpas` разработан для этого проекта.

Номер прерывания LPUART1 сверяется с [CMSIS STM32H743](https://github.com/STMicroelectronics/cmsis-device-h7/blob/master/Include/stm32h743xx.h). В версии 1.0.2 используется IRQ 142, вектор 158 и `ISER4` bit 14. Константа `IVT_INT_LPUART` из установленного `STM32H743VI.mpas` указывала вектор 156.
