# Aero15t · полная сборка ARM Pascal

Собраны все 34 исходника закреплённого проекта STM32F767ZI:
31 файл из `Aero15t.mppar` и три явно указанные зависимости.
Во всех вариантах созданы BIN, ELF, HEX, листинг и отчёт
`build-statistics.md`. Оригинальные файлы проверяются по SHA-256
перед сборкой и после неё.

## Размер BIN

| Сборка | Байты | Разница с mPARM | Статическая RAM ARM Pascal |
| --- | ---: | ---: | ---: |
| mPARM, сохранённый BIN | 67 120 | | |
| ARM Pascal Debug | 94 953 | +41,47 % | 50 112 |
| ARM Pascal Release | 70 081 | +4,41 % | 50 112 |
| ARM Pascal Release с `-Os` | 69 713 | +3,86 % | 50 112 |
| ARM Pascal Nucleo Release, HSE 8 МГц | 70 593 | +5,17 % | 50 128 |

Эталон размера взят из `C:/Project/2026-STM/Aero15t/Aero15t.bin`,
SHA-256 `38ba4e167adfbf38e5f40147b5274826b9835055838b2947da623f6ce076bef3`.
Соседние MPPAR и листинг совпали по SHA-256 с закреплёнными
копиями. Сравнение учитывает весь BIN, включая данные и выравнивание.

## Modbus и старт

Архив содержит период 2777 и границы 0, 462, 925, 1388, 1851
и 2314. Они воспроизведены целочисленным делением. Вызовы
CRC16 перенесены на вариант из того же модуля с указателем на байты.
Углы X/Y делятся в binary32 на константу с битами 0x40628F5C.
В четырёх полных образах машинная проба сравнила по 19 состояний
таймера, шесть полных запросов вместе с CRC и 1 024 угловых
ответа, включая полный FPSCR.

Все четыре образа дошли от вектора Reset до входа в `TimersInit`.
Проверены включение FPU, нулевое состояние 50 582 байт SRAM/DTCM
и копирование инициализированных данных из Flash. Отдельный образ
Nucleo прошёл модель переключения PLL на 216 МГц. Проверка
остановлена перед первой прикладной инициализацией периферии.
Записи в платы и аппаратной проверки Ethernet для Aero15t
на этом этапе не было.

В архиве `Aero15t.cfg` и пуле констант по 0x0800FA28
значения RCC_CR, PLLCFGR, CFGR равны 0x81, 0x24003010 и 0.
Поле `Clock` в MPPAR и значение Fosc в соседнем пуле указывают
216 МГц. Эти сохранённые значения RCC описывают HSI и не
подтверждают включение PLL. Для Nucleo собран отдельный
воспроизводимый профиль с внешним входом HSE 8 МГц в режиме bypass.

## Воспроизведение

Из корня ARM Pascal в PowerShell:

```powershell
$env:PYTHONPATH='.;tests;tmp/testdeps'
python tests/build_aero15t.py --profile debug
python tests/build_aero15t.py --profile release
python tests/build_aero15t.py --profile release --optimize-size
python tests/build_aero15t.py --profile release --nucleo-clock
python tests/run_f767_aero15t_modbus.py --image build/aero15t-compact-full/release --image build/aero15t-nucleo-full/release
python tests/run_f767_aero15t_reset.py build/aero15t-modbus-full/debug build/aero15t-modbus-full/release build/aero15t-compact-full/release build/aero15t-nucleo-full/release
```

Отчёты и машинные трассы находятся в подкаталогах `build/`,
указанных в командах.

Последующая [проверка Nucleo и Ethernet](F767_AERO15T_NUCLEO_2026-12-10.md) выполнена с отдельным вариантом для 10.17.3.15.
