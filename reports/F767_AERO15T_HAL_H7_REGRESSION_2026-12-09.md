# Контроль HAL Aero15t и машинная регрессия целей

## Aero15t и HAL STM32F767ZI

Контрольная команда с `--peripherals` теперь передаёт ранее проверенные
опции HAL. Исходный `HAL_STM32F7xx.mpas` в Aero15t побайтово совпадает с
GOZ-Window по SHA-256
`73e9c2a117cfaf74a231ecead46694e882e5f136546b45c03eea8a463d013588`.
`HAL_Ethernet.mpas` для GPIO также совпадает по SHA-256
`fc1a98ded40db18096742ededd1b5c40ccb285c610e89b577ec0740edbd04319`.
Адаптер проверяет эти файлы, форму объявлений регистров, места вызова
и область действия каждой опции.

Повторно прошли машинные пробы доступа к данным, FillChar, Move, MoveEx,
Set, DWT, SCB, GPIO, Delay_Cycle и SQRT_F4 в Debug и Release. Положительные
длины MoveEx совпали с архивным методом в 1536 случаях на профиль.
При нулевой длине ARM Pascal возвращается до чтения и записи памяти.
Архивная процедура в ограниченной пробе продолжала копирование.
[Реестр расхождений, D69](../docs/DISASSEMBLY_FINDINGS.md).

В обоих профилях Aero15t преобразовано 13 модулей. Первая диагностика
`MP022` относится к `CRC_CR.B7` в `Ethernet/uEtherFun.mpas:155:3`.
Полная линковка и запуск Aero15t остаются впереди.

## STM32H743VI

Нейтральные пробы прошли Debug и Release. Проверены инициализация AXI SRAM,
четыре трассы GPIO, сорок вызовов обёрток прерываний и размещение данных
D2/D3 с точными адресами и обнулением startup. Трассы находятся в
`build/h743-platform-probe/results.json` и `build/h743-sram/results.json`.

## STM32H723ZG

Для Debug и Release проверены точные результаты `Real` и `Extended`
при автоматическом выборе FPU и явном программном режиме. Пройден вход
через исходный файл и через `.mppar`. [Результаты](h723zg-float-oracle.json).

## Регрессия поддерживаемых целей

Прошли 120 машинных прогонов для десяти целей, по шесть проб в каждом из
двух профилей. Проверки включают размеры и значения типов, строки, CRC,
ширину обращений MMIO, runtime и startup. Журнал
`build/target-tests/overnight-20261209.json`. Ни одна из этих проб
не изменяла прошивки подключённых плат.

```powershell
$env:PYTHONPATH='.;tests;tmp/testdeps'
python tests/audit_aero15t_frontend.py --peripherals
python tests/run_h743_platform_probe.py
python tests/run_h743_sram.py
python tests/run_h723zg_float_oracle.py
python tests/run_targets.py --report build/target-tests/overnight-20261209.json
```
