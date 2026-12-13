# Параметр одной процедуры и одноимённая переменная другой при WITH Ptr^, 13 декабря 2026

**Все 20 пар BIN совпали побайтно.** В 40 образах Debug и Release проверены 40 960 аргументов и 53 840 итоговых значений. [Входные данные, отпечатки RTL, SHA-256 и измерения](with-peer-roles-20261213.json).

## Исходный отказ

На ревизии 35e0355 [нейтральная проба PeerRoles.mpas](../tests/test_with_peer_roles.py) получала MP021 в строке 17, столбце 11.

```pascal
program PeerRoles;
type T=record Orig:Word;Mirror:Word;end;
     PT=^T;
var Seen:DWord;
procedure Other(Input:Byte);
var Value:Byte;
begin
  Value:=Input;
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

Переименование только локальной переменной Value в Other и двух её употреблений в Separate устраняло отказ. При перестановке процедур исходный вариант получал MP021 в строке 11, столбце 11. При добавлении `TText=record Head:string[4];end;` отдельной строкой перед разделом глобальных переменных в исходном порядке возникала MP016 в строке 18, столбце 3. Все три случая теперь проходят перевод.

## Правило разрешения имён

[Анализатор](../compat/with_scopes.py) уже различал [локальные переменные](WITH_PEER_LOCALS_2026-12-13.md) и [параметры по значению](WITH_PEER_PARAMS_2026-12-13.md) разных процедур. Он требовал, чтобы у всех объявлений имени был один и тот же способ хранения. Это условие оказалось избыточным для независимых процедур верхнего уровня.

Теперь для каждого повторяющегося имени проверяются все позиции объявления, область действия, прямой тип Byte, Word или DWord и принадлежность к локальным переменным либо параметрам по значению. В каждой процедуре возможно ровно одно собственное объявление такого имени. Обход заголовка и раздела VAR по-прежнему проверяет роль по позиции. Обращение из главного блока или из процедуры без своего объявления запрещено. Когда хотя бы одно объявление является параметром, проверяется число аргументов при прямом вызове каждой из этих процедур. Процедура без параметров может вызываться по имени или с пустыми круглыми скобками.

Сохранены отказы при затенении глобального имени, совпадении с полем, типом, записью или указателем, повторе внутри одной процедуры и при передаче через VAR, CONST, CONSTREF либо OUT. По-прежнему исключены дополнительные обращения к указателю, смена адреса, вызовы между разными процедурами и использование этих скаляров внутри самого WITH. Полноценная проверка типов выражений и инициализации переменных выходит за рамки проверки имён. [Документация](../docs/WITH_SEMANTICS.md).

### Что изменилось в регрессии

Шесть прежних примеров с независимыми объявлениями теперь входят в положительную проверку `test_independent_names_formerly_rejected`. Это тесты перевода. Для исполнения использована отдельная проба с инициализацией всех читаемых значений.

- В [тесте локальных переменных](../tests/test_with_peer_locals.py) проверка обычного параметра перенесена в положительные случаи. Отрицательный случай теперь использует CONSTREF.
- В [тесте параметров](../tests/test_with_peer_params.py) в самой процедуре Other введён повтор имени параметра A в локальном списке.
- В [тесте независимых процедур](../tests/test_with_peer_routines.py) оба порядка объявления и варианты a, B проверяются с явным повтором Value в одной процедуре. Отрицательные случаи с двумя параметрами и одним фактическим аргументом сохранены.

## Проверка на ARM

[Проба](../tests/check_with_peer_roles.py) создаёт контрольный вариант distinct и вариант mixed. Внутри пары проверено, что исходники отличаются только семью переименованиями. Для SamplePeer и StoreGrouped проверены оба порядка объявления. Третья процедура CountVisits объявляется последней.

| Имя в варианте mixed | StoreGrouped | Другая процедура |
|---|---|---|
| SavedByte / sAVEDbYTE | локальная Byte | параметр Word в R0 |
| SavedWide | локальная DWord | параметр Word в R1 |
| SavedHalf | локальная Word | параметр DWord в R3 |
| First | параметр Byte в R3 | локальная Word |
| Second / sEcOnd | параметр Byte по адресу SP | локальная Word |
| Upper | параметр Word в R2 | локальная DWord |
| Tag | параметр Word по адресу SP + 12 | локальная DWord в CountVisits |

На каждый образ приходится 64 последовательности SamplePeer, StoreGrouped, SamplePeer. В модели Unicorn проверены 512 аргументов каждой из двух процедур, порядок вызовов, 1 346 значений в RAM и маркер завершения. До и после последовательностей вызывается CountVisits, сначала без скобок, затем с пустыми скобками. Два прибавления 65 537 дали 131 074 во всех 40 образах.

В дизассемблере каждого образа проверены три операции XOR и три записи слов в SamplePeer, копии полей и сравнение с 128 в StoreGrouped, а также два перехода BL к CountVisits. В Release для H743VI при порядке peer-first видны STRH по смещению 10 в 0x08000320 и CMP с 128 в 0x08000324. Инструкции BL в 0x08000436 и 0x080019BC ведут на 0x080003FC. Там LDR, ADDS и STR читают, увеличивают и сохраняют 32-битный счётчик.

### Стек и ABI

Обычная сборка FPC 3.2.2 с compact RTL, без явного выбора `-CaEABI`. ABI не менялся. Остатки SP измерены при входе в SamplePeer и StoreGrouped. Расход стека измерен от начального SP до минимального наблюдавшегося SP за запуск.

| Цель | Режим по манифесту | SP mod 8 | Стек Debug / Release, байт | Начало отпечатка RTL |
|---|---|---:|---:|---|
| STM32G030F6 | SOFT, поле abi отсутствует | 0 | 108 / 88 | 840208cb25c2 |
| STM32F103RB | soft-float | 4 | 192 / 172 | 341340bc3bb6 |
| STM32F401CC | Аргументы FP в основных регистрах, FPU включён | 4 | 192 / 172 | 2eaa23ad94d4 |
| STM32F767ZI | Аргументы FP в основных регистрах, FPU включён | 4 | 192 / 172 | 36d994fc7d5d |
| STM32H743VI | Аргументы FP в основных регистрах, FPU включён | 4 | 192 / 172 | 36d994fc7d5d |

Ограничение SD21 сохраняется. Остаток 0 для G030 относится к этой программе. Аргументы в пробе целочисленные. Внешние вызовы C, передача дробных значений и аппаратное исполнение здесь не проверялись.

## Повтор проверки

Из корня ArmPascal прошли 84 теста WITH и 35 тестов record. Последняя команда сохраняет исходники, образы, дизассемблер и verified.json в `build/with-stage-1010`.

```powershell
python -B -m unittest discover -s tests -p 'test_with*.py'
python -B -m unittest discover -s tests -p 'test_record*.py'
python -B tests/check_with_peer_roles.py
```

### Дополнительный перебор имён

В трёх процедурах проверены шесть смешанных распределений ролей имени Value, 27 сочетаний типов и шесть порядков объявления. Прошли все 972 перевода. В 2 916 вариантах с неправильным числом аргументов и 972 вариантах с затенением глобального имени получена MP021. Для повтора этот фрагмент Python выполняется из корня проекта.

```python
from itertools import permutations, product
from compat.frontend import translate, CompatibilityError
import sys
sys.path.insert(0,'tests')
from test_with_peer_roles import SOURCE, PEER
start, stop = SOURCE.index('procedure Store'), SOURCE.index('begin\n  Other(10);')
prefix, body = SOURCE[:SOURCE.index('procedure Other')], SOURCE[start:stop]
ok = refused = 0
for locals_ in product((False, True), repeat=3):
    if len(set(locals_)) == 1:
        continue
    for a,b,c in product(('Byte','Word','DWord'), repeat=3):
        peer = PEER.replace('Value:Byte;', f'Value:{a};')
        if not locals_[0]:
            peer = f'procedure Other(Value:{a}); begin Seen:=Value; end;\n'
        owner = body.replace('Value,Delta:Word', f'Value:{b};Delta:Word')
        if locals_[1]:
            owner = body.replace('Value,Delta:Word','Sample:Byte;Delta:Word')
            owner = owner.replace('var Item:T;',f'var Value:{b}; Item:T;')
            owner = owner.replace('Item.Orig:=Value;', 'Value:=Sample; Item.Orig:=Value;')
        if locals_[2]:
            tail = f'procedure Tail; var Value:{c}; begin Value:=3; Seen:=Value; end;\n'
            call, bad = 'Tail()', 'Tail(3)'
        else:
            tail = f'procedure Tail(Value:{c}); begin Seen:=Value; end;\n'
            call, bad = 'Tail(3)', 'Tail()'
        main = SOURCE[stop:].replace('Store(1,2);',f'Store(1,2); {call};')
        for order in permutations((peer,owner,tail)):
            src = prefix+''.join(order)+main
            assert 'with Ptr^ do begin' in translate(src)[0]
            ok += 1
            for old,new in (('Other(10)','Other(1,2)'), ('Store(1,2)','Store(1)'),
                            (call,bad), ('var Seen:', 'var vAlUe:Byte; Seen:')):
                try:
                    translate(src.replace(old,new))
                except CompatibilityError as error:
                    assert error.code == 'MP021'
                    refused += 1
                else:
                    raise AssertionError((order,new))
assert (ok,refused)==(972,3888)
print(ok,refused)
```
