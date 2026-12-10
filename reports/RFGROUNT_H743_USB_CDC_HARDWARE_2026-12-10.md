# RFGrountH743 · проверка USB CDC на плате

ST-Link подтвердил устройство `0x450`, ревизию V, 2 МиБ
Flash и напряжение цели 3,25 В. Перед программированием
сохранены две совпавшие полные копии Flash. Их SHA-256
`83231574a7117251488e0eed0dd832592b5867fde64c9dd9d033f3440a705db6`.

При первой записи CubeProgrammer потерял возможность
читать сектор 0 при верификации. Наблюдался
`FLASH_SR1=0x04000000`, флаг `DBECCERR1`.
Остальные проверенные области отвечали. Повторная запись
в режиме Under Reset при 950 кГц с дополнением BIN
до границы 32 байт прошла встроенную верификацию
и независимое чтение. [RM0433, FLASH_SR1](https://www.st.com/resource/en/reference_manual/rm0433-stm32h742-stm32h743753-and-stm32h750-value-line-advanced-armbased-32bit-mcus-reference-manual-stmicroelectronics.pdf#page=207).

Первая проверенная прошивка завершалась с кодом 219
в настройке системной частоты. SWD показал
`PWR_CR3=0x46`, `PWR_CSR1=0x4000` и `PWR_D3CR=0xC000`.
Питание ещё не было подтверждено и VOSRDY оставался
сброшенным. Для профиля `clock-hse25-h743` startup
сохраняет выбор LDO/BYPASS, завершает конфигурацию
питания и ждёт ACTVOSRDY перед очисткой AXI SRAM.
При тайм-ауте останавливается без обращения к RAM.
[RM0433, запуск питания](https://www.st.com/resource/en/reference_manual/dm00314099-stm32h742-stm32h743-753-and-stm32h750-value-line-advanced-arm-based-32-bit-mcus-reference-manual-stmicroelectronics.pdf#page=261).

## Итог на плате

- Release 58 929 байт. SHA-256
  `4f6748feb8379eaafc2bac119927c4217c73930e287755fffab072c110558cda`.
  Во Flash прочитаны и побайтно проверены все 58 944 байта
  выровненного образа.
- USB CDC зарегистрирован Windows как COM23
  (`VID_2DBC&PID_0403`, `H743-CDC-00001`).
  На двух запусках прошли команды `version` и `help`.
  Ответ содержал `PROJECT=RFGrountH743`.
- После запуска `PWR_CSR1=0xE000`, `PWR_D3CR=0xE000`,
  `RCC_CFGR=0x1B`, `CFSR=0` и `HFSR=0`.
  Счётчики USB подтвердили сброс, перечисление
  и выбор конфигурации.

Проверены 56 сценариев запуска в ARM-эмуляторе для
двух проектов и двух профилей. Прошли все 680
общих тестов. Исходные проекты не менялись.

Журналы записи, чтения и CDC находятся в
`build/h743-bench/20261210T094457Z`. Сборка для платы —
`build/h743-full-checkpoint/RFGrountH743/physical-power-release`.
