# ARM Pascal

Собственный инструментарий ARM Pascal на базе Free Pascal 3.2.2.
Цель разработки — совместимость исходников старых mikroPascal-проектов,
проверяемое исправление известных ошибок и развитие Object Pascal.

**В Git нужно помещать всю эту папку: `C:\Project\2026-STM\ArmPascal`.**
Репозиторий локальный; удалённый сервер пока не назначен.

## Сохранённая основа

- `fpc-arm/`: версия и патч FPC, сборка компилятора, startup и модуль STM32G030.
- `vscode-arm-pascal/`: исходники расширения VS Code.
- `arm-pascal.json`: отдельный проект OopBlink в этом репозитории.
- `reports/baseline/`: перенесённые результаты проверки исходного стенда STM32G.
  Это исторические результаты; они не означают аппаратной проверки каждой
  новой версии репозитория.
- `licenses/`: условия распространения компилятора и RTL FPC.

Полный checkout FPC загружается по зафиксированной версии и не входит в историю
этого репозитория. Наши изменения хранятся в `fpc-arm/fpc-3.2.2-g030.patch`.
Исходный компилятор MikroE и его закрытые библиотеки не входят в Git и поставку.
Для сравнительных тестов допускается временная локальная копия установленного
компилятора в игнорируемом `build/type-oracle/compiler`.

## Сборка основы

Windows, Python 3.10+, Git, GNU Arm binutils и GNU make/BusyBox из STM32CubeIDE.
Скрипты ищут установленный STM32CubeIDE в `C:\ST`; можно задать `ARM_GNU_BIN`
и `FPC_MAKE_BIN`.

```bat
python fpc-arm\prepare_sources.py
python fpc-arm\rebuild_toolchain.py
BuildArmPascal.cmd
python -m pip install --target tmp\testdeps -r requirements-test.txt
python fpc-arm\test_demo.py
```

На текущем компьютере в игнорируемый каталог скопированы проверенные инструменты
исходного стенда; его файлы не изменяются. Восстановление на другом компьютере
выполняется приведёнными командами.

## Порядок разработки

Один законченный этап → соответствующие тесты → отчёт → локальный коммит.
Плата и старые прошивки не перепрошиваются тестами совместимости автоматически.
Старые проекты читаются и копируются, но не редактируются.

Полная совместимость пока не реализована. H743, остальные строковые операции, обработчики
прерываний, `sbit`, закрытые библиотеки и размещение DMA требуют отдельных этапов.

## Первый слой совместимости

Реализован исходный адаптер для ограниченного проверенного подмножества
mikroPascal. Он сохраняет исходные файлы и компилирует преобразованные копии.
Модуль `compat/runtime/MikroTypes.pas` задаёт старые размеры типов:
`Integer=SmallInt`, `Boolean=LongBool`, `Real=Single`, `Extended=Double`.
Подключение автоматическое; изменять старые проекты не требуется.
Описание границ поддержки: [docs/COMPATIBILITY.md](docs/COMPATIBILITY.md).

```bat
python tests\run_compat.py
python tests\run_types.py
python tests\run_strings.py
python apc.py build tests\fixtures\CompatProbe.mpas --unit tests\fixtures\legacy\uCRSFDecodeLUT.mpas --output build\manual-probe --profile debug
```

Эта тестовая программа только для эмулятора. Она не предназначена для прошивки.
Результат проверки: `reports/compat-tests.json`.
Проверка типов: `reports/type-tests.json` — 53 совпадения с mikroPascal
в каждом профиле и два явно документированных расхождения (нестандартный Boolean
и правильный результат 64-битного сдвига).

Добавлены строки `string[N]` с индексом 0, копирование, `var string` и
`LongWordToHex`. Неизменённая копия старого `uCRC32` собирается и проходит
проверки текста, вещественных чисел и бинарных данных. Строковая проба даёт
34 совпадения с mikroPascal в Debug/Release; отчёт: `reports/string-tests.json`.
Выявленная ошибка старого CRC при нулевом count и включённом расчёте сохранена
отдельным отрицательным тестом; её исправление ещё не реализовано.

Анализ старого проекта (снимок должен быть новым каталогом):

```bat
python apc.py inspect C:\Project\FlyLab\RoketPas\RoketPas.mppar --snapshot legacy-snapshots\RoketPas-new --report reports\compatibility-RoketPas-new.json
```

В `reports/compatibility-*.json` сохранены инвентаризации двух старых проектов.
`legacy-snapshots/` исключён из Git; небольшие побайтовые тестовые образцы
в `tests/fixtures/legacy/` входят в историю вместе с контрольными суммами.

Рекомендуемый цикл:

```bat
python tests\run_compat.py
python tests\run_types.py
python tests\run_strings.py
git diff --check
git add <файлы завершённого этапа>
git commit -m "feat: описание проверенного изменения"
```

Коммит выполняется только после успешных тестов и просмотра изменений.

## Сравнение размера и эффективности кода

Воспроизводимые сравнения одинаковых программ с mikroPascal:

```bat
python tests\compare_sizes.py
python tests\compare_speed.py
```

[Отчёт с результатами и методикой](reports/CODE_EFFICIENCY_2026-12-06.md).
Размер измеряется по BIN; эффективность — по числу исполненных ARM-инструкций
в эмуляторе. Это не измерение тактов или времени на плате. Тесты не прошивают
плату; старые проекты и установленные библиотеки остаются без изменений.
