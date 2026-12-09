# Абсолютный массив регистров SYSCFG на F767

ARM Pascal принимает глобальный массив DWord с `absolute`,
`volatile` и `sfr` в проверенном окне из четырёх регистров
SYSCFG_EXTICR. Проверяются область видимости, выравнивание и
границы размещения. Тип и размер операций заданы как LongWord.
[Руководство STM32F767, SYSCFG_EXTICR4](https://www.st.com/resource/en/reference_manual/dm00224583-stm32f76xxx-and-stm32f77xxx-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=245).

Нейтральная проба сравнила чтения и записи для трёх значений
активных полей с блоком mPARM `0x0800ECB6..0x0800ECCC`.
В обоих новых образах сохранены два 32-битных чтения и две
32-битные записи по `0x40013814`. За ними проверены чтения
по индексу первого и последнего элементов. Уход за окно,
невыровненный адрес, локальная переменная и подмена типа отклоняются.
Повторно прошли шесть машинных проб скалярных SFR на F401 и
645 тестов адаптера.

Контроль Aero15t проходит 26 модулей в Debug и Release, включая
`SPI/uSPI.mpas` и `Libs/uCRC32.mpas`. Первая остановка
`Model/uMasterModel.mpas:54:14 MP016` относится к объявлению
`BufString:^string[255]`. Полная линковка остаётся впереди.

```powershell
$env:PYTHONPATH='.;tests;tmp/testdeps'
python tests/run_f767_absolute_sfr_array.py
python tests/audit_aero15t_frontend.py --peripherals
```

[Результаты машинной пробы](../build/f767-absolute-sfr-array/results.json).
