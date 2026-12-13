# Диагностика чтения проекта в драйвере mPARM

13 декабря 2026 г. • ArmPascal • Разбор параметра `-N`

При передаче отсутствующего проекта `apc.py mparm` завершался с кодом 1
и выводил только системное сообщение `[Errno 2] No such file or directory`
с путём. Вызывающий код не получал идентификатор ошибки драйвера.
Напрямую из `parse_mparm` выходил `FileNotFoundError`.

В [compat/mparm.py](../compat/mparm.py) все три операции чтения проекта
охвачены общей обработкой `OSError`. Теперь драйвер сообщает
`MPARM001: Cannot read -N project <путь>: <причина>`.
Процесс по-прежнему завершается с кодом 1. При изменении содержимого
между чтениями сохраняется отдельная диагностика.

## Воспроизведение

Из корня ArmPascal с отсутствующим файлом `absent.mppar` выполнены команды

```powershell
python -B apc.py mparm --output build/mparm-cli-edges/invalid -- -N build/mparm-cli-edges/absent.mppar
python -B apc.py mparm --output build/mparm-cli-edges/invalid -- -nbuild/mparm-cli-edges/absent.mppar
python -B -m unittest discover -s tests -p test_mparm_cli_edges.py -v
python -B -m unittest discover -s tests -p test_optimization_flags.py -v
```

Обе формы параметра дали код 1 и `MPARM001` в stderr. Файл
`build-result.json` не появился. Прошли 4 [новых теста](../tests/test_mparm_cli_edges.py)
и 4 проверки параметров оптимизации. Отказ в доступе во время разбора и
контрольного чтения смоделирован, отсутствие файла проверено также
в отдельных процессах. Компиляция и запуск прошивок не выполнялись.
Проверялся драйвер ArmPascal, поведение оригинального mPARM не измерялось.
