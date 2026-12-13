# G030 · исправление именованных аргументов Thumb-1 в сборщике

13 декабря 2026 года. [Инструкция](../fpc-arm/BUILD_EMBEDDED_EABI.md) · [первичная диагностика](THUMB_BARE_ARGS_2026-12-13.md) · [тест](../tests/check_thumb_bundled.py).

## Дополнительная ошибка при проверке узких инструкций

В исходнике с `assembler; nostackframe` именованный пятый аргумент после изменения адресации стал ссылаться на SP. Проверка кода выявила риск для LDRB, LDRH, STRB и STRH. В режиме Thumb-1 у этих инструкций нет прямой адресации через SP. В локальных пробах ldrb, ldrh и strh текст .s сохранял суффикс, однако применённый GNU as успешно кодировал операции как полное слово (9800 или 9000). Проверка в Pass1 внутреннего ассемблера не охватывает внешний ассемблер. Вариант только с изменённой адресацией не включён в разрешённые комплекты.

[Проверка ширины](../fpc-arm/embedded-thumb-sp-width.patch) выполняется до выдачи внешнего ассемблера в ensurethumbencodings. Такой исходник получает ошибку на строке инструкции. Проверяется Thumb-1, режим Thumb-2 не изменён. С опцией --thumb-bare-args обе поправки обязательны. Для пяти и шести патчей получены следующие контрольные суммы EXE.

| Дополнительные флаги | SHA-256 |
|---|---|
| --thumb-bare-args | `8324e7c42d385e75c1a39455a7114fb603f854a447d919eac20ce1ce4e1829a7` |
| --thumb-bare-args --objcopy-paths | `f3cdff2cdf5744ab82022854e3653007c9f90e897b76f553a069f54be9014ccf` |

## Проверки на модели

- В двух комплектах и двух профилях всего 384 прямых входа с проверкой R4–R11 и RAM и 48 возвратов из вызовов Pascal от Reset. Дополнительно 12 вызовов со смещениями SP на 128, 512 и 1 000 байт вернули 13, SP восстановлен. В пробах с 260 и 261 аргументом FPC отклонил количество параметров. Граница 1 020 байт этими вызовами не покрыта.
- В каждом комплекте отклонены четыре подмены манифеста и восемь некорректных сборок с узкими инструкциями. SetMemoryManager возвращает корректные PC и SP. Матрица compact RTL на шести CPU для совмещённого комплекта прошла во всех 14 образах, проверены 17 отказов и независимый контроль вызовов GCC. Ограничения SD21 для обычного ABI сохраняются.
- [Перенос RTL](../fpc-arm/copy_g030_rtl.py) проверен для трёх прежних и двух новых отпечатков. 20 образов, 17 отказов. Проверялись сохранённые комплекты по прежним путям и новые копии. Установка не менялась. Исполнение в модели Cortex-M0 для G030. На аппаратуре прогона не было.

Локальные протоколы находятся в build/bundled-args-d1iudhmw, build/abi-stage-1132/check-78g44qwc, build/abi-stage-1122/verify-77_v04k3 и build/cli-1451/check-328t8k7x.

```powershell
python -B tests/check_thumb_bundled.py build/abi-stage-1122/compiler-lda7dukq/bin/ppcrossarm.exe build/abi-stage-1122/compiler-yomgwqmh/bin/ppcrossarm.exe
python -B tests/check_g030_rtl_copy.py --pair build/spill-1132/r-zaam9xu9/compiler-u5lsn9rp/bin/ppcrossarm.exe build/abi-stage-1132/runtime-03wj_95b/units --pair build/abi-stage-1122/compiler-r8tprehn/bin/ppcrossarm.exe build/abi-stage-1132/runtime-prq_nv28/units --pair build/abi-stage-1122/compiler-7ix3txhd/bin/ppcrossarm.exe build/abi-stage-1132/runtime-he2ntsxg/units --pair build/abi-stage-1122/compiler-lda7dukq/bin/ppcrossarm.exe build/abi-stage-1132/runtime-71mr327q/units --pair build/abi-stage-1122/compiler-yomgwqmh/bin/ppcrossarm.exe build/abi-stage-1132/runtime-j1kd2s_d/units
```
