# Барьеры памяти и исполнения в исходниках ARM Pascal

Переводчик принимает самостоятельные инструкции `DMB`, `DSB` и `ISB` без операндов в блоке `asm` для выбранной цели ARM. Многострочные блоки передаются FPC с исходными строками. Блоки с другими инструкциями, метками и операндами сохраняют диагностику `MP009`. `Nop()` может работать в том же модуле.

Проверены Debug и Release на шести целях. Дизассемблирование подтвердило порядок `DSB`, `ISB`, `DMB`. На трёх STM32F401 проверены 32-битная запись перед парой `DSB`/`ISB` и 32-битное чтение после неё. Пробы исполнились в ARM-эмуляторе. Шесть отрицательных форм отклонены, общий набор прошёл 255 тестов. [Машинный отчёт](arm-barriers.json)

Модуль `uFlash.mpas` ServoEEPROM прошёл этап трансляции из побайтового снимка. Транслятор принимает семь из восьми модулей проекта. Изолированная сборка `uFlash` вместе с `uMCUConfig` на F401CC и F401RE дошла до отсутствующей константы `__FLASH_SIZE`. Запись и стирание Flash этой пробой не проверялись.

## Сверка листингов ServoEEPROM и ARM Pascal

В листинге mPARM для STM32F401CC `uFlash_FlashBarrier` содержит `DSB #15` по смещению `0x1966` и `ISB #15` по смещению `0x196A`. GNU `objdump` независимо декодирует штатный BIN с базой `0x08000000` как `dsb sy` (`F3BF 8F4F`) и `isb sy` (`F3BF 8F6F`). В Release-пробе ARM Pascal для той же цели по адресам `0x080001A6` и `0x080001AA` получены те же команды и машинные коды. [Листинг mPARM](../legacy-snapshots/listings-20261207/ServoEEPROM/ServoEEPROM.lst#L14587) · [Листинг ARM Pascal](../build/arm-barriers/STM32F401CC/release/BarrierProbe.disasm.txt#L115)

В ServoEEPROM `FlashWaitReady` сначала опрашивает `FLASH_SR.BSY`, затем вызывает `FlashBarrier` и проверяет флаги ошибок. Другие вызовы следуют за очисткой флагов `FLASH_SR`, установкой `FLASH_CR.LOCK` и сбросом `FLASH_CR` в конце программирования слова. `DSB` дожидается завершения предшествующих обращений ядра к памяти и регистрам. `ISB` очищает конвейер инструкций и заставляет ядро заново выбрать следующие команды. Готовность контроллера Flash определяет опрос `BSY`. [Исходник `uFlash`](../legacy-snapshots/autonomy-20261206/ServoEEPROM/uFlash.mpas#L86) · [ST PM0214, разделы 3.11.4–3.11.5](https://www.st.com/resource/en/programming_manual/pm0214-stm32-cortexm4-mcus-and-mpus-programming-manual-stmicroelectronics.pdf#page=184)

В том же образе ServoEEPROM при включении FPU код mPARM после записи в CPACR исполняет четыре `NOP` перед первым `VMRS`. В ARM Pascal после записи CPACR стоят `DSB` и `ISB` согласно последовательности ST. Статический разбор подтверждает различие инструкций. Влияние этого различия на запуск штатной прошивки не измерялось. [Реестр D38](../docs/DISASSEMBLY_FINDINGS.md) · [ST PM0214, раздел 4.6.6](https://www.st.com/resource/en/programming_manual/pm0214-stm32-cortexm4-mcus-and-mpus-programming-manual-stmicroelectronics.pdf#page=257)

- SHA-256 копии листинга `a9c92f39c57e1dd9833b17e3e8c9cdfdc424121d8ab85f6d91905a21a227cfe1`.
- SHA-256 копии штатного BIN `80e694f9f626e5987639801cd97c020d96b3f5be2d589ebbf1ef3c05e8db7e50`. [Происхождение BIN](SERVO_EEPROM_USB_BENCH_2026-12-08.md)

```powershell
$env:PYTHONPATH='.;tests;tmp/testdeps'
python tests/run_arm_barriers.py
```
