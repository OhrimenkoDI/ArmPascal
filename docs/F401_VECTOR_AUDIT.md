# Аудит номеров векторов STM32F401

Проверены все99 IVT_INT_* из копий Defs каждого STM32F401CC/RC/RE:
297 проверок констант. Расхождений с официальными таблицами ST не обнаружено.
В каждой таблице101 слово (16 системных позиций +85 внешних),34 зарезервированные
позиции среди индексов2…100. Дополнительно64 объявления CMSIS IRQn каждого
варианта сверены с позициями символов в startup; не только числовой диапазон.
Повреждение TIM2 и несогласованность CMSIS/startup обнаруживаются отрицательными
проверками в памяти. Это не общая гарантия правильности остальных Defs.

ST закреплён на ревизии8c79dcf2f1d866d139a5d66240083ae6194b6dd1.
Точные URL/SHA четырёх файлов: [manifest](../tests/reference/f401-vector-sources.json).
Источники: [заголовок F401xC](https://raw.githubusercontent.com/STMicroelectronics/cmsis-device-f4/8c79dcf2f1d866d139a5d66240083ae6194b6dd1/Include/stm32f401xc.h),
[таблица startup F401xC](https://raw.githubusercontent.com/STMicroelectronics/cmsis-device-f4/8c79dcf2f1d866d139a5d66240083ae6194b6dd1/Source/Templates/gcc/startup_stm32f401xc.s).
Вариант xE проверен отдельными соответствующими файлами из того же manifest.

## Различие интерфейсов

| Событие | legacy IVT (индекс) | CMSIS IRQn (внешний номер) | Смещение слова от VTOR |
|---|---:|---:|---:|
| TIM2 |44|28|176|
| DMA1_Stream4 |31|15|124|
| USART1 |53|37|212|
| OTG_FS |83|67|332|

Для внешнего IRQ: индекс=IRQn+16, смещение=4×индекс. Нельзя передать44
из IVT_INT_TIM2 в CMSIS-функцию, ожидающую IRQn28. Системные исключения
и reserved требуют отдельной обработки; отрицательные CMSIS-номера не
являются внешними IRQ. Различие отмеченоSD20 для проектирования нашего API.

## Граница готовности

Это аудит входных данных следующего этапа. `iv/ics` по-прежнему MP004,
нет собственного NVIC_IntEnable и поддержки ISR ABI. Нынешний startup
использует Default_Handler для внешних векторов; успешная сборка обычной
программы не означает, что пользовательский обработчик попадёт в таблицу.
Нужны проверенные привязка символов, Thumb-адреса, повторные/зарезервированные
векторы, сохранение регистров/стека, возврат из исключения, nesting и работа
периферийных флагов. Ни ARM-исполнение IRQ, ни аппаратные IRQ этим аудитом
не проверены. FPU/lazy stacking также не проверялись.

## Воспроизведение

Из корня ArmPascal сохранить файлы из manifest в build/f401-irq-audit;
SHA проверяются самим тестом. Копии Defs уже создаёт tests/run_gpio.py
в build/gpio-layer-tests/native-definitions/compiler/Defs.

```powershell
$sources = Get-Content tests/reference/f401-vector-sources.json -Raw | ConvertFrom-Json
New-Item -ItemType Directory -Force build/f401-irq-audit | Out-Null
foreach ($item in $sources.sources.PSObject.Properties) {
    Invoke-WebRequest -Uri $item.Value.url -OutFile (Join-Path build/f401-irq-audit $item.Name)
}
python tests/audit_f401_vectors.py
```

Оригинальные проекты и установленный компилятор не изменяются.
[Машинный отчёт](../reports/f401-vector-audit.json).

## Последующее исследование ISR (7 декабря, вечер)

Проверены реальные обработчики и тестовая оболочка на CC/RC/RE с явно
моделируемым входом/снятием кадра:1296 сценариев,324 вложения. Это следующий
исследовательский этап, не отмена MP004 и не проверка NVIC/аппаратуры.
Подробности: [ISR_ABI_INVESTIGATION.md](ISR_ABI_INVESTIGATION.md).

## Последующее включение production iv/ics

Ограниченная поддержка F401 теперь включена в основной frontend/startup и
проверена на реальной плате. Исторические результаты выше сохранены;
актуальный контракт, отказы и следующие блокеры: [INTERRUPTS.md](INTERRUPTS.md).

## Следующий завершённый этап: внешний NVIC API

Добавлена собственная библиотека `nvic-f401`, проверенная на ARM и аппаратуре.
Исторические ограничения выше уточняет [текущий контракт](NVIC_F401.md).
Системные исключения и SysTick остаются отдельным этапом.
