# Разность Char и чтение входов GPIO H7

Выражение `C - 'A' + 10` использует числовой код
символа в диапазоне 0–255. Обработка литерала сохраняет
его значение и порядок операций. На H743VI, H723ZG и
F401RC прошли 4 608 проверок в Debug и Release.

На всех 256 входах совпали два выражения с результатом
Byte в ARM Pascal и mPARM H743. Для результата LongInt
mPARM вставляет UXTH после вычитания и до прибавления 10.
При C=0 старый образ возвращает 65 449. ARM Pascal возвращает
числовую разность −87. В машинной пробе 97 значений показали
это расхождение. Оно зафиксировано в D158.

В `clock-registers-h7` добавлены чтения GPIOA_IDR с
0x58020010 и GPIOE_IDR с 0x58021010. Обоим адресам
соответствуют отдельные 32-битные операции. Два чтения
GPIOA_IDR внутри одного выражения получили разные
значения и сохранили исходный порядок. Всего проверены
396 обращений в пробе регистров H743/H723.
[Таблица CMSIS STM32H743](https://pigweed.googlesource.com/third_party/github/STMicroelectronics/cmsis_device_h7/+/834d18ff6b79e72e6ed93cc87a9f6b2d22e3340c/Include/stm32h743xx.h).

RFGrountH743 доходит до передачи двух элементов Byte
параметру Char в `uCLI6:886–887`. RoketPas проходит
арифметику Char и доходит до результата
`NMEAFieldChar(hemiField, 0)` в `GPS/uNMEA:246`.
Все 671 регрессионный тест прошёл. Aero15t Release
побайтно совпал с предыдущей сборкой, 70 081 байт Flash.

~~~powershell
$env:PYTHONPATH='.;tests;tmp/testdeps'
python tests/run_char_ordinal_subtraction.py
python tests/run_h7_clock_registers.py
python -m unittest discover -s tests -q
~~~

Машинные журналы `build/char-ordinal-subtraction/results.json`
и `build/h7-clock-registers/machine.json`.
