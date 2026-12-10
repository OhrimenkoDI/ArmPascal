# Совместимый atan2 на H743VI

Профиль legacy-atan2-h743 использует существующую ARM-реализацию
угла с порядком аргументов X, Y, принятым в исходниках RoketPas.
Профиль проверяет аппаратный FPU H743VI.

В каждой из сборок Debug и Release проверены 12 пар, включая
оси, четыре квадранта и неравные компоненты. В стандартном
режиме округления 6 из 12 значений побайтно совпали с mPARM,
максимальная разница 2,3841858 × 10⁻⁷ рад. С явным
--legacy-fpscr в Release побайтно совпали все 12.
Различие округления внесено в реестр как D170.
Все 705 тестов прошли, два контрольных Release совпали побайтно.

Debug и Release RoketPas проходят uQuaternion. После
привязки прямых регистров GPIOC и двух имён тактирования
USART6 обе сборки доходят до SPI1 в uFlashW25Q64.
[RM0433, aliases of RCC_APB2ENR](https://www.st.com/resource/en/reference_manual/rm0433-stm32h742-stm32h743753-and-stm32h750-value-line-advanced-armbased-32bit-mcus-stmicroelectronics.pdf#page=467).

Машинный журнал build/h743-legacy-atan2/results.json.
