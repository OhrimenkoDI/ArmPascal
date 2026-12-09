# Явное подключение uGeometry в копии Aero15t

В исходном списке `.mppar` 31 файл. С явным `Model/uModelData.mpas` в `uMainCycle` однозначно находились 21 из 22 прямых зависимостей. В списке отсутствовал модуль `uGeometry`, хотя его исходник сохранён в той же копии в `Libs/uGeometry.mpas`. Три архивных экземпляра `uGeometry.mpas` имеют 2 022 байта и одинаковый SHA-256 `7d4711eb965799037702a7263bc2164c24d148a60f6784570c9852f4b233f3cc`. Копия Aero15t объявляет `unit uGeometry` без собственных `USES`.

Воспроизведение из корня ArmPascal.

```powershell
python apc.py build legacy-snapshots/autonomy-20261206/Aero15t/Aero15t.mppar `
  --unit legacy-snapshots/autonomy-20261206/Aero15t/Model/uModelData.mpas `
  --unit legacy-snapshots/autonomy-20261206/Aero15t/Libs/uGeometry.mpas `
  --include-dir legacy-snapshots/include-dependencies/3ce0184da6850537 `
  --profile release --output build/aero15t-explicit-geometry `
  --fix ether-address-copies
```

Проверка использовала тот же вход `apc.build` и останавливала выполнение перед подготовкой ARM RTL. Добавление модуля прошло MP022 в `uMainCycle.mpas:3:1`. Следующая точка остановки — MP022 в `uMainCycle.mpas:72:3`, `RAM bit expression needs one visible directly declared scalar`. Контрольные суммы 74 файлов копии проекта и 6 файлов каталога include совпали до и после. Сводка находится в `build/single-var-string-literal/ugeometry-static/checkpoint.json`.

## Причина следующей диагностики

У присваивания в `uMainCycle` слева обычный импортированный `Byte` из интерфейса `uPerf`, справа импортированный `sbit`. Текущая проверка `Name.0` вызывает `ScalarScopes.resolve` для локального модуля и останавливается на левой части до разбора правой. Отдельная ветка с доказанным владельцем уже используется для импортированных `sbit`. Проверка прямого `USES` завершилась, для этой новой формы нужно отдельно доказать разрешение экспортированного скаляра и сохранение ширины записи и остальных битов на синтетике.

Сохранённый листинг mPARM для строки 72 показывает чтение источника через `LDR`, выделение одного бита `UBFX`, затем `LDRB`, `BFI` и `STRB` для `Byte`. Строка 73 имеет тот же порядок. Архивный листинг Aero15t имеет SHA-256 `6e196911a7378dcb7d5a11e5f4809d1f1e6ac90b971b977933722232a64e01ed`.
