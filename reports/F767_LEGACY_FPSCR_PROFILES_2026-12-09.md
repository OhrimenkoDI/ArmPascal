# STM32F767ZI · архивный FPSCR в GOZ-G2T и GOZ-Shuttle

Команды `apc.py build` и `apc.py mparm` принимают `--legacy-fpscr` вместе с `--dtcm-layout goz-g2t` или `--dtcm-layout goz-shuttle`. Опция требует аппаратного FPU STM32F767ZI. Прежняя команда `--goz-g2t-legacy-fpscr` даёт побайтно тот же BIN на GOZ-G2T. Режим по умолчанию сохраняется. `build-result.json` со включённой опцией содержит `startupFPSCRSetBits`.

Архив `___EnableFPU` обоих проектов выставляет биты `0x00C00000` через `VMRS`, `ORR` и `VMSR`. Это устанавливает округление к нулю и сохраняет остальные биты FPSCR. ARM Pascal воспроизводит эти операции после записи CPACR и барьеров `DSB` и `ISB`. [Регистрация исходного измерения](GOZ_G2T_LEGACY_FPSCR_2026-12-09.md)

Исполнены по четыре начальных шаблона FPSCR в обоих архивах и 40 проверок входа в `PASCALMAIN` на десяти сборках ARM. В каждом проверены холодный старт и сохранение других установленных битов. Общая опция добавляет 12 байт Flash на проверочных проектах.

| Проверочная прошивка | Debug, штатная → с опцией | Release, штатная → с опцией |
|---|---:|---:|
| GOZ-G2T | 1 701 → 1 713 Б | 1 517 → 1 529 Б |
| GOZ-Shuttle | 1 853 → 1 865 Б | 1 685 → 1 697 Б |

Это проверка startup и передачи параметра сборки. Полные приложения на Nucleo этим прогоном не проверялись. [Машинная проба](../tests/run_f767_legacy_fpscr.py)

```powershell
$env:PYTHONPATH='.;tests;tmp/testdeps'
python tests/run_f767_legacy_fpscr.py
python -m unittest test_startup_fpscr test_goz_g2t_legacy_fpscr
```
