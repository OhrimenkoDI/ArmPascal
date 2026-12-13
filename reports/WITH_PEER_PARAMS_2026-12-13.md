# Одноимённые параметры независимых процедур при WITH Ptr^, 13 декабря 2026

**Все 20 пар BIN совпали побайтно.** В 40 образах Debug и Release проверены 40 960 аргументов и 53 800 итоговых значений. [Входные данные, отпечатки RTL, SHA-256 и измерения](with-peer-params-20261213.json).

## Как воспроизвести отказ

На ревизии 66b5559 [минимальный пример PeerParams.mpas](../tests/test_with_peer_params.py) получал MP021 в строке 15, столбце 11.

```pascal
program PeerParams;
type T=record Orig:Word;Mirror:Word;end;
     PT=^T;
var Seen:DWord;
procedure Other(Value:Byte);
begin
  Seen:=Value;
end;
procedure Store(Value,Delta:Word);
var Item:T;
    Ptr:PT;
begin
  Item.Orig:=Value;
  Ptr:=@Item;
  with Ptr^ do begin
    Mirror:=Orig;
  end;
  Seen:=Item.Mirror+Delta;
end;
begin
  Other(10);
  Store(1,2);
end.

```

Переименование параметра Value и его использования только в Other устраняло отказ. При перестановке процедур исходный вариант получал MP021 в строке 11, столбце 11. При добавлении `TText=record Head:string[4];end;` отдельной строкой перед разделом глобальных переменных в исходном порядке возникала MP016 в строке 16, столбце 3. Все три случая теперь проходят перевод.

## Что изменилось

Проверка в [compat/with_scopes.py](../compat/with_scopes.py) признавала повторяющиеся имена только у локальных переменных. Теперь она отдельно допускает повтор имени у параметров по значению в независимых процедурах верхнего уровня. Каждое объявление проверяется по позиции и области видимости. Прямые типы Byte, Word и DWord могут различаться.

Проверка числа аргументов действует на прямые вызовы процедур, у которых повторяются имена параметров. Учитывается каждое имя внутри группы. Вызов `Other(10)` допустим для `Other(Value:Byte)`. Для `Other(Value,A:Word)` при наличии параметра A в другой процедуре он по-прежнему приводит к отказу. Проверка структуры вызова использует существующий разбор разделителей внутри круглых и квадратных скобок. Полная проверка типов остаётся за компилятором.

Не допускаются повтор внутри одной процедуры, совпадение имени параметра с локальной переменной, полем, типом или глобальным объявлением, использование общего имени за пределами процедур с собственным объявлением. Варианты VAR, CONST, OUT, дополнительные ссылки, изменение указателя и обращения к параметрам внутри WITH остаются закрыты. [Границы поддержки](../docs/WITH_SEMANTICS.md).

## Сравнение исполняемого кода ARM

[Проба](../tests/check_with_peer_params.py) формирует два порядка объявления процедур. Внутри каждой пары исходники отличаются только четырьмя переименованиями параметров и их употреблений в SamplePeer. Участки передачи значений сопоставлены при входе в процедуры.

| Имя | SamplePeer | StoreGrouped |
|---|---|---|
| First | Word в R0 | Byte в R3 |
| sEcOnd / Second | Word в R1 | Byte по адресу SP |
| BeforeWide | Word в R2 | DWord по адресу SP + 4 |
| Upper | DWord в R3 | Word в R2 |

На каждый образ приходится 64 последовательности SamplePeer, StoreGrouped, SamplePeer. В модели Unicorn проверены 512 аргументов каждой процедуры, порядок вызовов, 1 345 значений в RAM и маркер завершения. Сверены адреса символов и порядок процедур в ELF. Дизассемблер подтверждает операции EOR и STR в SamplePeer, копии полей и сравнение с 128 в StoreGrouped. Например, на H743VI в Release при порядке peer-first по адресам 0x08000316–0x08000320 видны копии байта из смещения 1 в 2, полуслова из 4 в 8 и расширение байта из 0 в полуслово по смещению 10.

### Стек и ABI

Обычная сборка FPC 3.2.2 с compact RTL, без явного выбора `-CaEABI`. ABI не менялся. Во всех парах и обоих порядках значения остатка SP одинаковы на входе в обе процедуры. Расход стека измерен от начального SP до минимального наблюдавшегося SP за запуск.

| Цель | Режим по манифесту | SP mod 8 | Стек Debug / Release, байт | Начало отпечатка RTL |
|---|---|---:|---:|---|
| STM32G030F6 | SOFT, поле abi отсутствует | 0 | 108 / 88 | 840208cb25c2 |
| STM32F103RB | soft-float | 4 | 192 / 172 | 341340bc3bb6 |
| STM32F401CC | Аргументы FP в основных регистрах, FPU включён | 4 | 192 / 172 | 2eaa23ad94d4 |
| STM32F767ZI | Аргументы FP в основных регистрах, FPU включён | 4 | 192 / 172 | 36d994fc7d5d |
| STM32H743VI | Аргументы FP в основных регистрах, FPU включён | 4 | 192 / 172 | 36d994fc7d5d |

Ограничение SD21 сохраняется. Остаток 0 для G030 относится к этой программе. Аргументы в пробе целочисленные. Внешние вызовы C, передача дробных значений и аппаратное исполнение здесь не проверялись.

## Повтор проверки

Из корня ArmPascal прошли 76 тестов WITH и 35 тестов record. Последняя команда сохраняет отдельные исходники, образы, дизассемблер и verified.json в `build/with-next`.

```powershell
python -B -m unittest discover -s tests -p 'test_with*.py'
python -B -m unittest discover -s tests -p 'test_record*.py'
python -B tests/check_with_peer_params.py
```

### Дополнительный перебор вызовов

Все 27 сочетаний типов параметра Value в трёх процедурах и все шесть порядков этих процедур дали 162 успешных перевода. В 972 вариантах с лишними или пропущенными аргументами получена MP021. Для повтора этот фрагмент Python выполняется из корня проекта.

```python
from itertools import permutations, product
from compat.frontend import translate, CompatibilityError
import sys
sys.path.insert(0,'tests')
from test_with_peer_params import SOURCE, PEER
start, stop = SOURCE.index('procedure Store'), SOURCE.index('begin\n  Other(10);')
prefix = SOURCE[:SOURCE.index('procedure Other')]
tail = 'procedure Tail(vAlUe:Word); begin Seen:=Value; end;\n'
main = SOURCE[stop:].replace('Store(1,2);', 'Store(1,2); Tail(3);')
ok = refused = 0
for a,b,c in product(('Byte','Word','DWord'), repeat=3):
    variants = (PEER.replace('Value:Byte', f'Value:{a}'),
                SOURCE[start:stop].replace('Value,Delta:Word', f'Value:{b};Delta:Word'),
                tail.replace('vAlUe:Word', f'vAlUe:{c}'))
    for order in permutations(variants):
        src = prefix+''.join(order)+main
        assert 'with Ptr^ do begin' in translate(src)[0]
        ok += 1
        for call,wrong in (('Other(10)','Other()'), ('Other(10)','Other(1,2)'),
                           ('Store(1,2)','Store(1)'), ('Store(1,2)','Store(1,2,3)'),
                           ('Tail(3)','Tail'), ('Tail(3)','Tail(1,2)')):
            try:
                translate(src.replace(call,wrong))
            except CompatibilityError as error:
                assert error.code == 'MP021'
                refused += 1
            else:
                raise AssertionError((order,wrong))
assert (ok,refused)==(162,972)
print(ok,refused)
```
