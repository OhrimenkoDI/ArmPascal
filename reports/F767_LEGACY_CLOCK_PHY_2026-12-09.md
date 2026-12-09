# RCC и PHY в архивах GOZ-Window, GOZ-Shuttle и GOZ-G2T

Штатный GOZ-Shuttle включает HSE без bypass и включает CSS. GOZ-G2T и GOZ-Window включают HSE bypass. Это существенное различие для Nucleo MB1137, где штатный вход HSE получает 8 МГц от MCO встроенного ST-Link. При отсутствии сети у архивного Shuttle первым делом проверяется, вышел ли процессор из ожидания HSE. [Маршрут тактовых сигналов Nucleo](F767_GOZ_WINDOW_CLOCK_AUDIT_2026-12-09.md)

Литералы CFG и записи машинного кода сверены с архивными BIN и листингами. Старт записывает RCC_CR после маски 0x000FFFFF. Затем ждёт готовности HSE, отдельно включает PLL, ждёт его готовности и проверяет SWS.

| Архив | RCC_CR в CFG | Первая запись RCC_CR | Ветвь цикла ожидания HSERDY |
| --- | --- | --- | --- |
| GOZ-Shuttle | 0x01090080 | 0x00090080 | 0x0801A112 |
| GOZ-G2T | 0x01050080 | 0x00050080 | 0x0801912E |
| GOZ-Window | 0x01050080 | 0x00050080 | 0x08008C5E |

RCC_PLLCFGR равен 0x29403604 во всех трёх образах. Параметры HSE 8 МГц, M=4, N=216, P=2, Q=9 дают VCO 432 МГц, SYSCLK 216 МГц и выход PLLQ 48 МГц. RCC_CFGR 0x00009402 задаёт AHB без деления, APB1 ÷4 и APB2 ÷2. Номинальные HCLK, PCLK1, PCLK2 равны 216, 54 и 108 МГц. [Цикл GOZ-Shuttle](../legacy-snapshots/listings-20261207/GOZ-Shuttle/G3D.lst#L54929) · [Физическая проверка старта GOZ-Window](F767_GOZ_WINDOW_CLOCK_STARTUP_2026-12-09.md)

## Ethernet

HAL_Ethernet.mpas имеет одинаковый SHA-256 во всех трёх снимках. Активная конфигурация использует RMII с LAN8742A по адресу MDIO 0 и GPIO AF11. Образы передают HCLK 216 МГц в выбор делителя MDC, который при этих условиях равен 102. PA8 выводит MCO1 от PLL ÷4, то есть 54 МГц. Опорные 50 МГц для RMII на штатной MB1137 поступают от PHY на PA1. [Разводка ETH и MCO](F767_GOZ_WINDOW_CLOCK_AUDIT_2026-12-09.md)

## Что записать при пуске

- Если ответа нет, зафиксировать PC, RCC_CR и RCC_CFGR. Для запущенного PLL проверять HSERDY, PLLRDY и SWS=2. Поле SW в RCC_CFGR показывает запрошенный источник до завершения переключения. PC у ветви из таблицы и HSERDY=0 относятся к стадии HSE.
- Когда системный такт вышел на PLL, зафиксировать link на порту и значения SYSCFG_PMC, RCC_AHB1ENR, ETH_MACCR, ETH_MACMIIAR и ETH_DMASR. Бит 23 SYSCFG_PMC подтверждает выбор RMII. Лишь после проверки этих состояний имеет смысл сопоставить MAC-регистры, ARP и ICMP на выбранном интерфейсе.
- Для GOZ-Shuttle и GOZ-G2T использовать проверенный изолированный порядок, 32-байтовый echo и восстановление исходного W7. Накопленные результаты локальной сверки отражают машинный код до запуска, а не наблюдения с платы. [Протокол и архивные BIN](F767_LEGACY_BENCH_PREFLIGHT_2026-12-09.md)

~~~powershell
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONPATH='.;tests;tmp/testdeps'
python tests/audit_f767_legacy_bench_archive.py
python tests/audit_f767_legacy_clock_phy.py
~~~

Два прогона дали одинаковый «build/f767-legacy-bench-preflight/clock-phy.json». SHA-256 «fb220e095a376fbd30421354975859c0ea7491201e3b7e1478bbd4170ad57701».
