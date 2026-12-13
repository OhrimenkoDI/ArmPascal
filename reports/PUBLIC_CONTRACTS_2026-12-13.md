# Проверка публичных процедур при замене целого модуля

13 декабря 2026 года, исходная точка f4be719.

В предыдущем проходе при замене модуля USB на собственный транспорт шесть сигнатур сравнивались внутри теста. Теперь `python -m compat.public_contracts` отдельно проверяет выбранный интерфейс до сборки, а после неё сверяет входы mparm и цепочки вызовов в ARM-коде. Команда не изменяет проект, его файлы, результаты сборки и поведение `--external-contract`. Если проверка не прошла, её код возврата ненулевой. Для автоматической публикации его нужно проверять отдельно от результата mparm.

## Граница совместимости ServoEEPROM

Использована [та же проверенная копия и отдельный проект](F401_EXTERNAL_USES_2026-12-13.md) с собственным USB и ранее введённой поправкой `servo-flash-addresses`. Повторно собраны Debug и Release. SHA-256 образов совпали с предыдущими. Исходную команду пользователя без адаптаций этот опыт не проверяет.

- У шести выбранных подпрограмм совпали сигнатуры. Для каждой нашёлся статический путь вызовов от main, в том числе через CLI6Process, CLI6ExecLine и CLI6Reply к SendBufUSBOTGCDC.
- `--all-public` обнаружил отсутствие четырёх из десяти обычных публичных подпрограмм. Это CDCClassInit, CDCClassDeInit, CDCClassSetup, CDCEP0RxReady. В режиме с явным перечнем они видны в omittedRoutines.
- Два внешних объекта и шесть внешних функций остаются в excludedExternal. Строгий режим `apc.py mparm --external-contract` по-прежнему отклоняет эту замену с MP028. Проверка публичных подпрограмм его не удовлетворяет.
- Выводы относятся к форме объявлений и статическим цепочкам вызовов. Реализация, поведение периферии и двоичная совместимость с библиотекой MikroE не подтверждены. Приложение не запускалось.

## Как повторить

Команда `python -B tests/check_f401_external_uses.py` из корня репозитория выполняет оба прохода с пересборкой. Чтобы отдельно проверить уже созданный Release, используйте PowerShell.

```powershell
$params = @(
  'build/cc-1411/servo/ServoEEPROM.mppar',
  '--exclude-unit', 'uUSBOTGCDC401.mpas',
  '--replacement', 'libraries/usb/uUSBOTGCDC401.mpas',
  '--routine', 'USBOTGCDCInit', '--routine', 'USBOTGCDCProcess',
  '--routine', 'USBOTGCDCAvailable', '--routine', 'USBOTGCDCReadByte',
  '--routine', 'USBOTGCDCConfigured', '--routine', 'SendBufUSBOTGCDC'
)
$api = python -B -m compat.public_contracts @params | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw 'Preflight failed' }
python -B -m compat.public_contracts @params --expect-sha256 $api.contractSha256 --build-result build/cc-1411/servo/whole-unit/release/build-result.json
```

При новой сборке сохраняйте contractSha256 до запуска mparm. Он учитывает выбранные имена, пути, хеши проекта, исходников и PLD, флаги процессора, объявления и пропуски. Повторный запуск требует тот же хеш. Выбор путей и байты проверяются повторно в конце. Из ELF во временном каталоге штатными GNU objcopy и objdump заново получаются BIN и дизассемблер. Проверка сопоставляет их с сохранёнными артефактами и требует для каждого имени единственную достижимую цель прямых вызовов. Косвенные вызовы и полностью встроенные процедуры таким способом не подтверждаются.

Поддержан один заменяющий Pascal-модуль, указанный отдельно от оставшихся источников проекта. Дополнительные каталоги передаются через повторяемый `--include-dir`. Активные INCLUDE, FPUTYPE и правки в самом заменяющем модуле либо его импортируемых зависимостях отклоняются. Сохраняются ограничения типов проверки EXTERNAL. Для ошибки в сигнатуре MP028 указывает файл, строку и столбец объявления.

## Проверки

```powershell
python -B tests/test_public_contracts.py
python -B tests/test_public_contracts.py --link-probe
python -B tests/check_f401_external_uses.py
python -B tests/test_external_contracts.py
python -B tests/test_external_uses.py
python -B tests/test_mparm_external_contract.py
python -B tests/test_external_storage.py
```

Прошли 8 новых и 36 смежных тестов. Отрицательные случаи включают изменение исходников во время сравнения, несовпадение хешей, изменение BIN и дизассемблера, подмену Char на Byte, недостижимую процедуру и попытку выбрать EXTERNAL как обычную процедуру.

В модели F401CC и F401RC проверены четыре ARM-образа нейтральной пробы. Debug занимает 1333 Б Flash и 172 Б статической RAM, Release — 1021 и 160 Б. Во всех случаях результат `[4, $8002010E, $8002000C, $E3]`. Файлы с хешами, путями вызовов и результатами доступны локально в `build/cc-1411/verified.json` и `build/cc-1411/servo/verified.json`.
