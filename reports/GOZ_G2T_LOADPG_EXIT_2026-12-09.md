# GOZ-G2T · точный LoadPG после безусловного Exit

Опция `--fix goz-g2t-load-pg-exit` позволяет пройти MP001 в `uTranslate.mpas:769`. Она принимает ровно один файл с SHA-256 `cac7dd77871bad18451bb0ded13180812ccefa2d223b6b099b178425f0e4e4ac` и проверяет границы процедуры `LoadPG(dval:Word)` и безусловный `Exit` первым оператором. В подготовленной копии неисполняемый хвост строк 752–841 заменяется пробелами. Прототип, вызовы, `Exit`, завершающий `end` и исходные номера строк сохраняются. У GOZ-Shuttle отдельная опция и отдельный хеш. [Исходная процедура](../legacy-snapshots/autonomy-20261206/GOZ-G2T/uTranslate.mpas#L747)

Архив содержит только `SUB SP,#36`, `ADD SP,#36` и `BX LR`. Из точной подготовленной копии извлечена и собрана процедура. В каждом профиле проверены 312 возвратов самой процедуры и 312 вызовов через обёртку, использующую исходный аргумент после возврата. Все трассы оставляют фиксированные слова и контрольные соседи без изменений и возвращают прежний SP. Полный набор из 584 тестов прошёл. Аппаратной проверки этого этапа не было. [Листинг](../legacy-snapshots/listings-20261207/GOZ-G2T/G2T.lst#L39396) [Машинная проба](../tests/run_goz_g2t_loadpg.py)

| Профиль пробы | BIN | SHA-256 |
|---|---:|---|
| Debug | 1 149 Б | `9fb13eaaba0e645d65bee1e031ff77e8f350b83558c13406b5b24724cb9bd0af` |
| Release | 921 Б | `1669700f0baf4a473ea2929b141d3aa140bb8f700ebf7c52b3a6b2bb6ea831ce` |

С двумя опциями `ether-address-copies` и `goz-g2t-load-pg-exit` сухой импорт проходит весь `uTranslate` и останавливается в `uMainCycle.mpas(1362,13)` на `with arPr[0] do begin`, MP016. Полной прошивки GOZ-G2T ещё нет.

```powershell
$env:PYTHONPATH='.;tests;tmp/testdeps'
python tests/run_goz_g2t_loadpg.py --frontend-only
python tests/run_goz_g2t_loadpg.py --compile
python -m unittest test_goz_g2t_loadpg test_goz_shuttle_loadpg
```
