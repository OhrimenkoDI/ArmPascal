# Сумма ASCII-литерала и Byte в элементе строки

Адаптер поддерживает запись ASCII-литерала плюс непосредственно
объявленный Byte в отдельный байт строки. Тип смещения проверяется
по области видимости. Запись хранит младшие восемь бит результата
и допускает строковое поле записи.

Все 1 566 ARM-результатов совпали с mPARM H743. Проверены Debug
и Release на H743VI, H723ZG и F401RC, все 256 значений смещения,
модульная переменная, параметр по значению и сохранность соседних
байтов, включая терминатор. Все 692 регрессионных теста прошли.
Контрольные Release RFGrountH743 и Aero15t совпали побайтно.

RoketPas проходит GPS/uGPSStub. Debug и Release теперь доходят
до арифметики длины в SDCard/uSDFileTransfer.mpas:293 при
проверке длины строки относительно вычисляемой позиции.

~~~powershell
$env:PYTHONPATH='.;tests;tmp/testdeps'
python tests/run_string_byte_ordinal_sum.py
python -m unittest discover -s tests -q
~~~

Машинный журнал build/string-byte-ordinal-sum/results.json.
