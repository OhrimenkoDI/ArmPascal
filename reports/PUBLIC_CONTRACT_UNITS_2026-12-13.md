# Публичный интерфейс F401 с дополнительными модулями mparm

13 декабря 2026 года, исходная точка d9f5b19.

**На проверенной копии исходного ServoEEPROM.mppar подтверждены шесть цепочек вызовов** собственного транспорта USB в Debug и Release. Отдельное описание проекта для этого запуска не создавалось. Приложение не запускалось.

## Что изменилось

До исправления публичная проверка не видела ArmUSBEP0 и завершалась с MP028 в uUSBOTGCDC401.mpas(3,14). На нейтральной программе с Helpers та же ошибка возникала в Storage.mpas(1,20). Драйвер mparm уже умел подключать эти зависимости по `--unit`.

Теперь `python -m compat.public_contracts` принимает повторяемый `--unit` в том же порядке. Владелец и имя модуля проверяются по активному заголовку. Принимаются .pas и .mpas. Дополнительные исходники участвуют в проверке USES и в построении цепочек вызовов от main.

До сборки в contractSha256 входят дополнительные пути, имена, порядок, хеши и каталоги поиска. После сборки сверяются extraUnits, additionalSources, resolvedInputs, список `--unit` и замена `--emcl-unit` в команде повтора, а также её SHA-256. Сохраняется повторная проверка BIN и дизассемблера по ELF. Изменение порядка модулей выявляется даже после пересчёта хеша аргументов. Это независимая команда проверки. Её статус нужно учитывать отдельно от результата mparm.

## Снимок ServoEEPROM

Файлы из `legacy-snapshots/autonomy-20261206/ServoEEPROM` сверены с описью до и после проверки. SHA-256 проекта `ab19f045b00472e38ecef7cc808e9f8eb4e71615659b2ba14fa5887043735ff3` не изменился. Четыре -SP указывают на изолированные Defs, Uses/ST M4, проверенную копию и пустой Timer. Исходные каталоги пользователя и закрытые библиотеки не читались.

Для сборки указаны `--fpc-settings`, исключение старого модуля, замена на `libraries/usb/uUSBOTGCDC401.mpas`, 11 дополнительных файлов через `--unit` (uMCUConfig и десять зависимостей USB), библиотеки F401 и `--fix servo-flash-addresses`. Ранее выявленные [три преобразования адресов](MPARM_EXTRA_UNITS_2026-12-13.md) без этой поправки остаются отдельным вопросом. Команда mPARM без адаптаций здесь не заявляется как поддержанная.

| Профиль | Flash, Б | Статическая RAM, Б | SHA-256 BIN |
|---|---:|---:|---|
| Debug | 38 937 | 2060 | `cc85437953f455fde437b0ca98fc8bf4aa528ca53b3d8713a99ba299bb23d0b6` |
| Release | 25 169 | 2056 | `db06ff3d8c1879cba8c765a63f2c0319b0d17e59a3034447e14103626c39732e` |

Оба образа совпали с [контрольными сборками](PUBLIC_CONTRACTS_2026-12-13.md). В дизассемблере присутствуют три прямых вызова из main — USBOTGCDCInit, USBOTGCDCProcess и USBOTGCDCConfigured. Путь до USBOTGCDCAvailable и USBOTGCDCReadByte проходит через CLI6Process. Для SendBufUSBOTGCDC найдена цепочка main → CLI6Process → CLI6ExecLine → CLI6Reply → SendBufUSBOTGCDC.

При `--all-public` остаются четыре отсутствующие подпрограммы из десяти — CDCClassInit, CDCClassDeInit, CDCClassSetup, CDCEP0RxReady. Строгий `--external-contract` отклоняет все восемь отсутствующих экспортов старой библиотеки. Предупреждение MPARM005 сохранено. Работа USB, функциональная эквивалентность и двоичная совместимость не подтверждены.

## Воспроизведение

```powershell
python -B tests/test_public_contract_units.py
python -B tests/test_public_contract_units.py --link-probe
python -B tests/check_public_extra_servo.py
```

Повторная проверка созданного Release из корня ArmPascal использует сохранённый список параметров и предварительный хеш.

```powershell
$record = Get-Content -Raw build/cc-1421/servo/verified.json | ConvertFrom-Json
$params = $record.publicArguments
python -B -m compat.public_contracts @params --expect-sha256 $record.preflight.contractSha256 --build-result build/cc-1421/servo/release/build-result.json
```

Пройдены 8 новых и 48 смежных тестов. Отрицательные пробы включают ошибочный заголовок, возврат исключённого файла через жёсткую ссылку, конфликт имён, изменение файла во время проверки, устаревшие метаданные и изменение аргументов повтора.

Выполнены восемь запусков нейтрального кода в модели F401CC и F401RC с Debug, Release и повтором команд. Подтверждена цепочка main → Facade.ViaValue → Storage.Update через дополнительный модуль. Проверены шесть BL, отсутствие обращений к MMIO и значения `[4, $8002010E, $8002000C, $E3]`. Debug занимает 1381 Б Flash и 180 Б статической RAM, Release — 1037 и 168 Б. Повторы совпали по SHA-256 BIN и аргументов. Подробные результаты находятся в `build/cc-1421/neutral/verified.json` и `build/cc-1421/servo/verified.json`.
