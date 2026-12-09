# GOZ-G2T · фиксированный бит аварийного останова

GOZ-G2T проходит прежнюю MP022 в `uTranslate.mpas:226` на присваивании `msManEmerStop := 1`. Все три обращения расположены вне двух `WITH TrSt` на строках 315–320 и 692–697. В обоих `WITH` записываются только `Pt_x`, `Pt_y`, `Pt_CosFi` и `Pt_SinFi`. Прямой `USES uPerf` приводит к публичной привязке `msManEmerStop : sbit at MainStatus.0`, где `MainStatus` объявлен как `DWord absolute 0x2000F000`. Поддерживаются проверенная установка бита и условный сброс по результату чтения этого бита. Другие фиксированные биты через эту проверку не разрешаются. [Декларация](../legacy-snapshots/autonomy-20261206/GOZ-G2T/uPerf.mpas#L90) [Два WITH](../legacy-snapshots/autonomy-20261206/GOZ-G2T/uTranslate.mpas#L315)

| Участок | Трасса 32-битных доступов к `0x2000F000` |
|---|---|
| `STOP!!`, строка 226 | Чтение и запись с установленным битом 0. |
| `RESET!`, строки 255–256, бит 0 уже сброшен | Одно чтение. |
| `RESET!`, строки 255–256, бит 0 установлен | Чтение для условия, повторное чтение и запись со сброшенным битом 0. |

Трассы совпали по адресу, ширине, значениям и порядку в архивном Thumb и в ARM Pascal. Архив использует значение `0x2000F000` из литерального пула `0x080056C0`. Проверено 78 архивных сценариев и по 156 машинных сценариев Debug и Release, включая проход по каждому `WITH` без обращений к `MainStatus`. Остальные биты и контрольные соседние слова сохраняются. Полный набор из 576 тестов прошёл. Аппаратной проверки этого этапа не было. [Листинг STOP](../legacy-snapshots/listings-20261207/GOZ-G2T/G2T.lst#L33923) [Листинг RESET](../legacy-snapshots/listings-20261207/GOZ-G2T/G2T.lst#L34035) [Машинная проба](../tests/run_goz_g2t_manual_stop.py)

| Профиль пробы | BIN | SHA-256 |
|---|---:|---|
| Debug | 2 081 Б | `1466e9ae84b2833febe9feffd6e4c45bff8ad8e0a1cfbcf582165fe8ac083513` |
| Release | 1 705 Б | `1b30aabd6a36c21e931e71731d168ab789fc5570bfb902de23a8ccab22f7e15e` |

Следующая диагностика сухого импорта неизменной копии GOZ-G2T возникает в `uTranslate.mpas(263,11)` на `oxUZ1_ParSet := 0`, MP022. Полной прошивки GOZ-G2T ещё нет.

```powershell
$env:PYTHONPATH='.;tests;tmp/testdeps'
python tests/run_goz_g2t_manual_stop.py --compile
python tests/run_goz_g2t_irq_org.py --frontend-only
python -m unittest discover -s tests -p 'test_*.py'
```
