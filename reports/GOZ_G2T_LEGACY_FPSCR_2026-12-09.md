# GOZ-G2T · явный архивный FPSCR при старте

`--goz-g2t-legacy-fpscr` устанавливает биты `0x00C00000` в `FPSCR` после включения аппаратного FPU STM32F767ZI и до входа в Pascal. Опция требует `--dtcm-layout goz-g2t` и отклоняется в soft-float и на другой цели. Существующий startup выполняет `DSB` и `ISB` после записи CPACR перед чтением FPSCR. Три инструкции `VMRS`, `ORR` и `VMSR` воспроизводят значение, измеренное в архивном `___EnableFPU`. [Архив и холодный старт](GOZ_G2T_RESET_RAM_ABI_2026-12-09.md)

Без опции Debug и Release сохраняют прежние BIN и входят в Pascal с `FPSCR=0`. С опцией оба входят с `FPSCR=0x00C00000`. Каждый профиль сохранил 302 записи нуля при старте, 33 измерения накладок и соседние контрольные слова. Размер обоих проверочных BIN вырос на 12 байт. При одинаковом FPSCR ранее совпали все 1 548 скоростей в `Step6Hidro`; при холодном значении ARM Pascal отличались восемь скоростей на единицу. [Матрица скоростей](GOZ_G2T_FINITE_REAL_THRESHOLDS_2026-12-09.md) [Проверка startup](../tests/run_goz_g2t_dtcm_profile.py)

| Профиль пробы | BIN | SHA-256 |
|---|---:|---|
| Debug | 1 713 Б | `f5d5a7222caea65acfb1898000f4215881dedcb416492c4c5c808b05850bb098` |
| Release | 1 529 Б | `a2a7995a06eb0806a46e3a5dc1cb19d62da6c6d57e1e14d1a2193b66e5c84fa3` |

Результат сборки с опцией включает `startupFPSCRSetBits`. Это проверка startup изолированной прошивки, полного GOZ-G2T на плате ещё нет.

```powershell
$env:PYTHONPATH='.;tests;tmp/testdeps'
python tests/run_goz_g2t_dtcm_profile.py --legacy-fpscr --compile
python -m unittest test_goz_g2t_legacy_fpscr
```
