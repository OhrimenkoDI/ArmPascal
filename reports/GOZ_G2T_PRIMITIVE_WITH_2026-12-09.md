# GOZ-G2T · два фиксированных WITH arPr[0]

Опция `--fix goz-g2t-primitive-with` проверяет четыре точных исходника по SHA-256 и разрешает два `WITH arPr[0]` в `uMainCycle.mpas:1362,1617`. Оба блока записывают `stylePr`, `x1`, `y1`, `x2`, `y2`, `kspeed`, затем `len`. Первый читает `FieldWinTargetX`, `FieldWinTargetY`, `FieldWinX`, `FieldWinY`. Во втором блоке сначала читается текущая позиция, затем целевая. Проверены публичный массив из 1 024 элементов обычной RAM, прямой импорт записей и `Dist2`, границы обоих блоков и буквальный индекс 0. `tPrimitive` занимает 56 байт, `tFieldWindow` — 68 байт. [Первый блок](../legacy-snapshots/autonomy-20261206/GOZ-G2T/uMainCycle.mpas#L1362) [Второй блок](../legacy-snapshots/autonomy-20261206/GOZ-G2T/uMainCycle.mpas#L1617)

Все 16 архивных сценариев и по 16 сценариев ARM Pascal Debug и Release совпали по порядку чтений `FieldWindow`, семи записям в `arPr[0]`, битам каждого аргумента `Dist2` и результата. Контрольные байты обоих элементов массива сохранены. Архивная проба исполнила сохранённые `_Dist2`, `_sqrt`, `_frexp` и `_ldexp`. Для вызова `Dist2` mPARM загружает четыре аргумента из обычной RAM по смещениям `+4,+8,+12,+16`. ARM Pascal в обоих профилях читает их как `+16,+12,+8,+4`. Аргументы переданы в том же порядке и с теми же битовыми значениями. [Архив первого вызова](../legacy-snapshots/listings-20261207/GOZ-G2T/G2T.lst#L26683) [Архив второго вызова](../legacy-snapshots/listings-20261207/GOZ-G2T/G2T.lst#L27654) [Машинная проба](../tests/run_goz_g2t_primitive_with.py)

| Профиль пробы | BIN | SHA-256 |
|---|---:|---|
| Debug | 2 129 Б | `2b685d71d65ca8aea118230edd5772a7b5dba7e8f44f87020b286acc77ee256c` |
| Release | 1 801 Б | `9fe0338c4861183e8cf5b93c64d3ec6265392a177b0f906ab9d529b64c5fa9f7` |

С опциями `ether-address-copies`, `goz-g2t-load-pg-exit` и `goz-g2t-primitive-with` сухой импорт проходит оба `WITH` и доходит до более раннего `uMainCycle.mpas(141,8)`, MP022. В этой диагностике импортёр не распознаёт сравнения публичных полей `MainVar.uFront1…uFront4` типа `Byte`. Полный набор из 588 тестов прошёл. Полной прошивки GOZ-G2T ещё нет. Аппаратной проверки этого этапа не было.

```powershell
$env:PYTHONPATH='.;tests;tmp/testdeps'
python tests/run_goz_g2t_primitive_with.py --compile
python -m unittest test_goz_g2t_primitive_with
```
