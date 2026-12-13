# Compact RTL для ARM embedded EABI

[Сборщик](build_embedded_rtl.py) создаёт отдельные модули `system`, `objpas` и `heapmgr` с явным `-CaEABI`. Требуются локальные Git-объекты ArmPascal `92ad43b` и FPC 3.2.2 из зафиксированного upstream.lock.json, Python и GNU ARM binutils. Для нового EXE следуйте [инструкции сборки компилятора](BUILD_EMBEDDED_EABI.md). Сохраняйте его вместе с `build.json`.

Из корня ArmPascal в PowerShell выполните

```powershell
$compiler = python -I -S -B fpc-arm/build_embedded_eabi.py
if ($LASTEXITCODE -ne 0) { throw 'Ошибка сборки компилятора' }
$units = python -I -S -B fpc-arm/build_embedded_rtl.py --compiler $compiler --target STM32F401CC
if ($LASTEXITCODE -ne 0) { throw 'Ошибка сборки RTL' }
python -I -S -B fpc-arm/build_embedded_rtl.py --compiler $compiler --target STM32F401RC --verify $units
if ($LASTEXITCODE -ne 0) { throw 'Несовместимая RTL' }
$options = @(Get-Content -Raw (Join-Path $units 'compiler-args.json') | ConvertFrom-Json)
& $compiler @options -WpSTM32F401RC -iTO
```

Последняя команда выводит `embedded`. Передавайте массив `@options` каждому вызову FPC для модулей и программы. В этой версии FPC указание `-Tembedded` только внутри файла `@cfg` оставило целевой системой WinCE при разборе `-Wp`. Для линковки нужны также соответствующие файлы начальной загрузки и модуль контроллера. Изолируйте каталоги собственных модулей и объектных файлов для разных ABI и FPU.

Каждая сборка создаёт новый каталог `build/abi-stage-1132/runtime-*/units`. В нём лежат шесть файлов PPU/O, массив параметров с абсолютными путями и `rtl-result.json`. Выделите отдельный каталог для модулей проекта. Проверка RTL отклоняет посторонние файлы .pp, .pas, .p, .ppu, .o и .a в каталоге units, поскольку компилятор добавляет его к путям поиска. После изменения сборщика заново создайте комплект RTL. Для повторного использования укажите `--verify` и тот же вариант FPU. Проверяются SHA-256 EXE, скрипта сборки компилятора по его манифесту, ассемблера, файлов RTL и соответствие параметров. Совместимость определяется архитектурой и FPU, поэтому F401CC и F401RC могут использовать один набор.

- `--source-repo` выбирает локальный Git FPC. По умолчанию используется `fpc-arm/source`.
- `--gnu-bin` или `ARM_GNU_BIN` задаёт каталог `arm-none-eabi-as.exe`. Автопоиск рассчитан на STM32CubeIDE 2.1.0.
- `--fpu auto` использует профиль контроллера. Доступны также `soft` и `hardware` при наличии FPU. Профиль VFP не включает EABIHF.
- Для STM32G030F6 используйте новый EXE с исправленным возвратом Thumb-1 и пересоберите RTL. Сборщик отклоняет старый манифест без патча. См. [проверку G030F6](../reports/THUMB_FRAME_2026-12-13.md).

Для EXE с `--objcopy-paths` действует тот же порядок. Проверка сверяет признак варианта и точный набор из четырёх патчей. При `--verify` сохранена поддержка комплектов D195 от 13 декабря с закреплёнными хешами прежней пары сборщиков и тремя патчами. Проверки архитектуры, ABI, FPU, EXE, аргументов и артефактов сохраняются. После переноса каталога RTL создайте новый комплект из-за абсолютного пути `-Fu`. См. [результаты проверки](../reports/EABI_BUNDLES_2026-12-13.md).

[Проверка Debug и Release](../tests/check_abi_rtl.py) запускается командой `python -B tests/check_abi_rtl.py --compiler $compiler`. Для неё дополнительно нужна проверенная сборка Unicorn. Подробности приведены в [отчёте](../reports/ABI_RTL_2026-12-13.md).
