# Области видимости SysTick в GOZ-Window

Для выбранной библиотеки `systick-f767` импортёр проверяет границы `WITH <имя> DO BEGIN … END` и запрещает подмену принадлежащих библиотеке имён в заголовке и теле. Вложенные `BEGIN`, `CASE` и `TRY` учитываются при поиске конца тела. Неоднозначные формы, в том числе `WITH Pt^ DO` и тело без `BEGIN`, сохраняют диагностику MP023. Для `CLASS` и `OBJECT` сохраняется запрет на уровне модуля.

Именованные списки `LABEL` с запятыми теперь проверяются по объявленным именам. Метка `Jump_Err` проходит эту проверку. Метка, совпадающая с именем библиотеки, числовая метка и неизвестная форма списка остаются MP023.

В неизменённом `Drv_Ethernet.mpas` блоки `WITH Eth_Connect_Lid` и `WITH Eth_Connect_Dsp` занимают строки 2507–2522 и 2525–2541. Чтения `STK_VAL` на строках 2492 и 2864 находятся за пределами обоих блоков.

## Проверки

- Изолированная сборка mPARM вернула `[0, 42, 0]` на штатной пробе с переходом по имени метки.
- ARM Pascal Debug и Release для STM32F767ZI прошли по три эмулируемых сценария. В каждом было ровно два 32-битных чтения SysTick VAL, оба вне `WITH`, и ни одной записи в его регистры.
- Чтобы проверить один и тот же исходник в обоих компиляторах, ARM-адаптер теста передал `-Sg` в FPC. Параметры штатной сборки остались прежними, а директива `{$goto on}` по-прежнему диагностируется препроцессором ARM Pascal.
- 309 модульных тестов прошли. Итоги ARM и mPARM сохранены в [f767-runtime-library-scopes-tests.json](f767-runtime-library-scopes-tests.json).
- Полный импорт GOZ-Window прошёл прежний MP023 и выдал MP016 в `Drv_Ethernet.mpas(2507,3)` при проверке импортированных строк. Плата в этом этапе не использовалась.

```powershell
$env:PYTHONPATH='.;tmp/testdeps'
python tests/run_f767_runtime_library_scopes.py
python apc.py build legacy-snapshots/autonomy-20261206/GOZ-Window/GOZWindow.mppar --include-dir legacy-snapshots/include-dependencies/2a0aa9370b00a96b --profile release --output build/f767-runtime-library-scopes/goz-window --fix goz-window-ether-addresses --library systick-f767 --library uart2-rx-dma-f767
```
