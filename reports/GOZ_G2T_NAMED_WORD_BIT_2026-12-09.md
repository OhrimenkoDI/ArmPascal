# GOZ-G2T · именованные биты полей Word

Точная копия GOZ-G2T проходит прежний MP022 в `uPerf.mpas:518` на выражении `InpPhys.4 := arUZparam[1].StatusWord2.swb_OutStageEn`. Адаптер F767 принимает именованный бит, если видит однозначный публичный массив в обычной RAM, постоянный индекс в объявленных границах, поле примитивного типа `Word` и публичную нетипизированную константу 0–15 в модуле массива. Такой селектор допустим при чтении, записи и сравнении. Определение `swb_OutStageEn = 0` взято из `uCANDrive`. [Исходное объявление](../legacy-snapshots/autonomy-20261206/GOZ-G2T/Navi/uCANDrive.mpas#L79)

| Выражение | Архив mPARM | ARM Pascal |
|---|---|---|
| `uPerf:518`, `InpPhys.4 := arUZparam[1].StatusWord2.swb_OutStageEn` | `LDR` с `0x2000A338` загружает оба соседних поля. `UBFX` извлекает бит 16. | `LDRH` со смещения +2 читает `StatusWord2` и берёт бит 0. Затем выполняется прежняя пара 32-битных чтения и записи `InpPhys` по адресу `0x2000F004`. |
| `uPerf:588`, `arUZparam[1].ControlWord2.cwb_InHibit := not OutPhys.5` | `LDR` читает `OutPhys` по `0x2000F014`. После инверсии бита 5 следует 32-битная пара `LDR/STR` по `0x2000A338`. | Сохраняет порядок доступа и инверсию. Пара `LDRH/STRH` меняет только `ControlWord2`. |

У поля `ControlWord2` ширина 16 бит, следующее поле `StatusWord2` расположено со смещения +2. В пробе с изменением `StatusWord2` между чтением и записью mPARM перезаписал это изменение. Запись полуслова ARM Pascal сохранила его. Архивные Thumb-инструкции и литералы исполнены на исходных адресах. [Чтение в листинге](../legacy-snapshots/listings-20261207/GOZ-G2T/G2T.lst#L39769) [Запись в листинге](../legacy-snapshots/listings-20261207/GOZ-G2T/G2T.lst#L40128)

Каждый профиль прошёл 96 сравнений полных трасс чтения, 192 сравнения трасс записи и 6 сравнений в самом `uCANDrive`. В 96 сценариях записи моделировалось изменение соседнего поля. Проверялись точные адреса, ширина, порядок и значения 32-битных флагов и каждого затронутого слова. Использованы все 88 байт исходного массива. Полный набор из 569 тестов прошёл. Аппаратной проверки этого этапа не было. [Машинная проба](../tests/run_goz_g2t_named_word_bit.py)

| Профиль пробы | BIN | SHA-256 |
|---|---:|---|
| Debug | 1 973 Б | `ad2083e1a79e19842cdf3aadbe35f63d6bcfbc34174169b5c73072fad8f7601b` |
| Release | 1 577 Б | `e20f5d526f79bc14f037356fb5c4416470c2609fe3156c54f94c2bd9a9395b05` |

Следующая диагностика сухого импорта возникает в `uTranslate.mpas(226,9)`, MP022 `Only directly imported ordinary F767 RAM sbit is verified outside bounded WITH scopes`. Полной прошивки GOZ-G2T ещё нет.

```powershell
$env:PYTHONPATH='.;tests;tmp/testdeps'
python tests/run_goz_g2t_named_word_bit.py --compile
python tests/run_goz_g2t_irq_org.py --frontend-only
python -m unittest discover -s tests -p 'test_*.py'
```
