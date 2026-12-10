# STM32H7. Регистры RCC, PWR и GPIO

## Имена регистров

Опция `--library clock-registers-h7` добавляет 31 имя 32-битных
регистров питания, тактирования и GPIOA/E для STM32H743VI и STM32H723ZG.
Адреса сверены с картами RCC, PWR и GPIO в RM0433/RM0468 и таблицами CMSIS.
[RM0433](https://www.st.com/resource/en/reference_manual/rm0433-stm32h742-stm32h743753-and-stm32h750-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf).
[RM0468](https://www.st.com/resource/en/reference_manual/dm00603761.pdf).
[Таблица CMSIS для H723](https://pigweed.googlesource.com/third_party/github/STMicroelectronics/cmsis_device_h7/+/834d18ff6b79e72e6ed93cc87a9f6b2d22e3340c/Include/stm32h723xx.h).

В четырёх машинных образах проверены по 96 обращений. Для каждого
из 31 регистра проверены одна запись и два чтения с разными значениями.
Каждое обращение было 32-битным. Дополнительно проверены чтение GPIOH_IDR
по адресу `0x58021C10` и изменение одного бита GPIOJ_ODR по адресу
`0x58022414`. Для H723 исправлен базовый адрес GPIO и сохранён
пропуск GPIOI, которого нет в карте этого микроконтроллера.

## Зарезервированный бит RCC

В восьми модулях рабочей копии RoketPas `RCC_AHB1ENR.B2` объявлен
как `DMAMUX1EN`. В архивном листинге RoketPas SHA-256
`d67465c62a068c523e99286c8f271e8bc7cfd03821703ae7b8695a110982adf4`
на `0x08052576…0x0805257E` видны чтение `RCC_AHB1ENR`,
`ORR #4` и запись. RM0433 относит биты 2–4 к зарезервированным.
В этом же регистре `DMA1EN` занимает бит 0, `DMA2EN` — бит 1.
То же распределение подтверждено для H723.
[RM0433, RCC_AHB1ENR](https://www.st.com/resource/en/reference_manual/dm00314099-stm32h742-stm32h743753-and-stm32h750-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=454).

ARM Pascal выдаёт MP022 при объявлении `sbit` на битах 2–4
аппаратного `RCC_AHB1ENR` на обеих целях. В RoketPas следующий
шаг — перенос проверенной последовательности включения DMA1/DMA2
с чтением регистра перед доступом к контроллеру. Ошибка старого
листинга исходит из объявления в исходнике.

## Полная сборка

RFGrountH743 проходит привязку регистров и оставляет два вызова
`Delay_ms` в `uUSBCDCH743:770/796`. RoketPas останавливается на
подтверждённой диагностике `uUSART2DMA:22`. Проверки платы H743
и H723, генерации USB-частоты и USB-обмена ещё впереди.

Все 657 регрессионных тестов прошли. Aero15t Release занимает
70 081 байт. SHA-256 совпал с предыдущей сборкой
`f0fde622cadaa20efaedd30e7033a6f74555837b85087f212981af2675f337c4`.

~~~powershell
$env:PYTHONPATH='.;tests;tmp/testdeps'
python tests/run_h7_clock_registers.py
python -m unittest discover -s tests -q
~~~

Машинный журнал `build/h7-clock-registers/machine.json`.
