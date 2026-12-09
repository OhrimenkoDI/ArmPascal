# Резервы RAM в ARM Pascal Statistics 0.2.3

В **ARM Pascal: Show Build Statistics** раздел **Summary** показывает адрес и размер каждого фиксированного резерва. Когда запись DTCM занимает часть выделенной области, отчёт показывает размер записи и считает физическую область один раз. В **ARM Pascal: Compare Build Statistics** видна разница общих резервов. Если старый отчёт не записал эту величину, соответствующая ячейка и разница отмечены прочерком.

## GOZ-Window Release

Статистика повторно извлечена из сохранённого ELF STM32F767ZI с бинарным образом 34 045 байт. При повторном разборе содержимое BIN, ELF и прежних отчётов совпало по SHA-256. Новые JSON и Markdown лежат в «build/statistics-fixed-ram/goz-window-release».

| Область | Адрес | Байт |
| --- | --- | ---: |
| UART5 RX DMA | 0x2000EB94 | 130 |
| UART2 RX DMA | 0x2000EC82 | 130 |
| Фиксированная запись DTCM | 0x2000F000 | 240 |
| Сумма физических резервов | | 500 |

В SRAM1/SRAM2 компоновщик выделил 136 620 байт статических данных из 393 216. Для стека и кучи доступно 256 596 байт. DTCM находится в отдельном банке памяти.

## Проверка выпуска

Пять Python-тестов расширения прошли, включая пересечение резервов, вложенную запись и старый формат. В отдельном тестовом профиле VS Code 1.149.1 прошли восемь проверок. Использовались сохранённые GozStend Debug и Release и нейтральные данные для новых строк статистики. [Результаты VS Code](vscode-build-comparison-tests.json)

Пакет «vscode-arm-pascal/dist/arm-pascal-0.2.3.vsix» содержит 15 файлов расширения и манифеста. Размер 28 866 байт. SHA-256 «bf12cd331f1dc38fbd65b4efe5b1f14d3e2b30027b44adb0e7e3e5d283c27c4c». Установку этого пакета не проводили.

~~~powershell
python -m unittest discover -s vscode-arm-pascal/test -p backend_test.py
python vscode-arm-pascal/tools/run_integration.py --statistics
python vscode-arm-pascal/tools/package_extension.py
~~~
