# Одноимённые формальные параметры Config в GOZ-Window

При несовпадении типов одноимённых параметров ARM Pascal проверяет границы процедур. Для перехода к строковому полю записи компилятор использует объявление `VAR`, действующее в текущем теле. Остальные параметры сохраняют свой собственный тип и обычные операции. Проверка оставляет MP016 при совпадении имён в одной процедуре, при затенении переменной, при нескольких разных типах записей и при неподтверждённых границах вложенной процедуры.

В `Drv_Ethernet.mpas` три прототипа на строках 617–619 и три реализации `Ether_Init`, `Ether_Start`, `Ether_DHCP` принимают `VAR Config: TEth_Config`. После препроцессинга манифеста их тела занимают соответственно строки 2488–2542, 2548–2577 и 2588–2659. Семь отдельных процедур принимают указатель `Config: pEth_Config`.

| Процедура | Строки тела |
|---|---:|
| `Packet_Bootp_DHCP_Discover` | 1434–1475 |
| `Packet_Bootp_DHCP_Request` | 1481–1531 |
| `ARP_Process` | 1657–1699 |
| `ICMP_Process` | 1705–1732 |
| `NBNS_Process` | 1740–1829 |
| `UDP_Process` | 1835–1853 |
| `TCP_Process` | 2212–2472 |

## Проверки

- Изолированная программа с единицей трансляции и одноимёнными прототипами проверяет запись строки через `VAR Config`, чтение и запись `Word` через параметр-указатель и сохранность соседнего поля. Все семь значений совпали в mPARM и ARM Pascal Debug/Release для STM32F767ZI. Результаты сохранены в [f767-record-formals-tests.json](f767-record-formals-tests.json).
- Прошли 317 модульных тестов, включая несовпадение типов в одной процедуре, повторное объявление в локальном `VAR`, вложенную процедуру и непрямую декларацию параметра.
- Полный импорт прошёл проверку областей `Config`. Следующая остановка находится в `Drv_Ethernet.mpas(136,28)`, MP016 `String constants require a unique module-level direct string[N] declaration`. Реальная константа `cEth_Config_HostName` инициализируется списком байтов и объявлена через `THostName = string[16]`. Плата в этом этапе не использовалась.

```powershell
$env:PYTHONPATH='.;tmp/testdeps'
python tests/run_f767_record_formals.py
python apc.py build legacy-snapshots/autonomy-20261206/GOZ-Window/GOZWindow.mppar --include-dir legacy-snapshots/include-dependencies/2a0aa9370b00a96b --profile release --output build/f767-record-formals/goz-window --fix goz-window-ether-addresses --library systick-f767 --library uart2-rx-dma-f767
```
