# ARM Pascal. Ложная ошибка MP003 для поля записи за пределами WITH

13 декабря 2026, исходное состояние `b016fbe`. Проверен адаптер исходного текста. Компиляция и запуск на плате не выполнялись.

## Наблюдение

Присваивание `V.b0:=1` обращается к объявленному полю типа Byte. Адаптер принимает его без WITH. Если добавить отдельный завершённый блок WITH до присваивания или после него, адаптер сообщает об обращении к биту регистра. Замена имени поля на `b17` воспроизводит тот же отказ. Имя `Tag` проходит.

```pascal
program P;
type R=record b0:byte;Tag:byte;end;
var V:R;
begin
  with V do begin Tag:=2;end;
  V.b0:=1;
end.
```

## Воспроизведение

Из корня ArmPascal в PowerShell выполнить следующий фрагмент.

```powershell
@'
from compat.frontend import translate, CompatibilityError
head='program P;\ntype R=record b0:byte;Tag:byte;end;\nvar V:R;\nbegin\n'
block='  with V do begin Tag:=2;end;\n'
use='  V.b0:=1;\n'
for name,body in [('control',use),('before',use+block),('after',block+use),('inside','  with V do begin V.b0:=1;end;\n')]:
    source=head+body+'end.'
    try:
        generated,_=translate(source,'probe')
        print(name, 'passed',generated.endswith(body+'end.'))
    except CompatibilityError as error:
        print(name,error)
'@ | python -B -
```

| Вариант | Результат до исправления | Критерий для регрессии |
|---|---|---|
| control | passed True | Сохранить присваивание |
| before | MP003 (5,5) | Принять присваивание до WITH |
| after | MP003 (6,5) | Принять присваивание после END |
| inside | MP003 (5,21) | Сохранить защиту внутри WITH |

В обоих вариантах вне WITH сообщение одинаково, `Register bit-field access is not implemented`. С отдельной записью для WITH отказ также воспроизводится. Вариант `R=record Tag:byte;case byte of 0:(b0:byte);1:(b1:word);end` сохраняет отказ после END.

## Локализация

[allowed_members](../compat/record_members.py#L386) уже вычисляет границы каждого структурного WITH и отклоняет неразрешимые границы. Однако [условие в цикле по полям](../compat/record_members.py#L566) исключает обычное имя вида `b` с цифрами при наличии любого WITH в модуле. Поэтому проверка типа владельца и существования поля не выполняется. [findings](../compat/frontend.py#L146) видит отсутствующую позицию в списке разрешённых обращений и выдаёт MP003.

Для исправления достаточно позволить проверку владельца и поля при доказанном нахождении обращения вне всех структурных WITH. Сохранить отказ для позиции внутри блока, непроверенной границы, неизвестного поля, скалярной переменной, затенения и неоднозначного импорта. Не добавлять глобальных исключений по имени поля.

[Тесты записей](../tests/test_records.py) прошли 20/20, [тесты полей](../tests/test_record_members.py) прошли 3/3. Последние уже проверяют запрет `with V do V.b0:=1`. При расширении тестового покрытия следует добавить обе позиции вне структурного WITH и отдельный контроль внутри него.

```powershell
python -B -m unittest discover -s tests -p test_records.py
python -B -m unittest discover -s tests -p test_record_members.py
```

SHA-256 проверенной версии `compat/record_members.py` равен `13e093fc09d9a57fcdb4fa8e40b5130dbd010f48a7175596078c12402d02aadc`.
