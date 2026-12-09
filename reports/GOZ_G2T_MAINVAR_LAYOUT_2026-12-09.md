# GOZ-G2T · измерение раскладки MainVar

Из точного препроцессированного проекта извлечены 16 объявлений типов, необходимых для `tMainVar`. SHA-256 развёрнутого графа `3b6f33ea8f635ce36f7200e1df21699d70787066ed0b2fd81ed06ad247cf61c0`. Две независимые ARM Pascal пробы в Debug и Release дали размер `tMainVar` **1 208 байт**, одинаковые размеры всех 16 типов и одинаковые смещения всех 92 верхнеуровневых полей. Размер записи и 17 смещений сверены с независимыми адресами в архивном листинге. [Исходная запись](../legacy-snapshots/autonomy-20261206/GOZ-G2T/VarConst/uMainVar.mpas#L145) [Машинная проба](../tests/run_goz_g2t_mainvar_layout.py)

| Проверенные поля | Смещения от начала MainVar |
|---|---|
| `MainStatus`, `InpPhys`, `InpProg`, `InpMask`, `InpUser`, `OutPhys`, `OutProg`, `OutMask`, `OutUser` | +0, +4, +8, +12, +16, +20, +24, +28, +32 |
| `WinState`, `WinStateInd`, `WinControl`, `WinControlInd` | +36, +38, +40, +42 |
| `uFront1`, `uFront2`, `uFront3`, `uFront4` | +156, +157, +158, +159 |

Листинг размещает `MainVar` в диапазоне `0x2000F000`–`0x2000F4B7` включительно. Следующий объект `arPrograms` начинается ровно с `0x2000F4B8`. В препроцессированных модулях сверены 16 числовых абсолютных объявлений в DTCM. Это `MainVar`, 14 накладок `uPerf`, в том числе байт `SSafetyFailure` по адресу `0x2000F003`, и `uCANDrive.MainStatus0` по адресу `0x2000F000`. У последней накладки листинг показывает используемый бит `sHiPosition0` по тому же адресу. [Таблица символов](../legacy-snapshots/listings-20261207/GOZ-G2T/G2T.lst#L55000) [Граница записи](../legacy-snapshots/listings-20261207/GOZ-G2T/G2T.lst#L55095)

| Профиль пробы | BIN | SHA-256 |
|---|---:|---|
| Debug | 3 313 Б | `4dd841fcbd22eb6017755062f1a3468a5cc569ba2b4a7d382cc76450cfea979c` |
| Release | 2 849 Б | `d94eca66e20ad9cbd22ffee219694d5185dc906e0c758028e132e08a404f5a91` |

Полная таблица измерений формируется в `build/goz-g2t-mainvar-layout/layout-results.json`. Проба измеряет запись в обычной RAM и проверяет, что резервируемая в будущем область DTCM остаётся нетронутой. Линковка `tMainVar` по архивному адресу и стартовое обнуление в текущей пробе ещё не проверены. Изменений в backend и аппаратных проверок на этом этапе не было.

```powershell
$env:PYTHONPATH='.;tests;tmp/testdeps'
python tests/run_goz_g2t_mainvar_layout.py --prepare-only
python tests/run_goz_g2t_mainvar_layout.py --compile
```
