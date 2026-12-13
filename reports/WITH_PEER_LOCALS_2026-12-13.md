# Одноимённые локальные переменные при WITH Ptr^, 13 декабря 2026

**Во всех 20 парах BIN совпали побайтно.** В 40 свежих сборках Debug и Release проверены 40 960 аргументов на входе и 53 800 итоговых значений. [Измерения, входные данные и SHA-256](with-peer-locals-20261213.json).

## Исходный отказ

На ревизии 36aea34 [минимальная проба PeerLocals.mpas](../tests/test_with_peer_locals.py) приводила к MP021 в строке 19, столбце 11.

```pascal
program PeerLocals;
type T=record Orig:Word;Mirror:Word;end;
     PT=^T;
var Seen:Word;
procedure Other(Value:Byte);
var Scratch:Byte;
begin
  Scratch:=Value;
  Seen:=Scratch;
end;
procedure Store(A,B:Word);
var Item:T;
    Scratch:Word;
    Ptr:PT;
begin
  Scratch:=B;
  Item.Orig:=A;
  Ptr:=@Item;
  with Ptr^ do begin
    Mirror:=Orig;
  end;
  Seen:=Item.Mirror+Scratch;
end;
begin
  Other(10);
  Store(1,2);
end.
```

Переменная Scratch в Other имеет тип Byte, в Store она имеет тип Word. Переименование только в Other в Separate устраняло отказ. При перестановке процедур исходный вариант получал MP021 в строке 13, столбце 11. При добавлении типа `TText=record Head:string[4];end;` перед разделом глобальных переменных в исходном порядке срабатывала MP016 в строке 20, столбце 3. Все три варианта теперь переводятся.

## Проверка областей видимости

Раньше анализатор требовал единственное объявление каждого локального имени во всей программе. В `compat/with_scopes.py` теперь для каждой позиции объявления учитывается процедура, к которой оно относится. Повторяется только имя прямой локальной переменной типа Byte, Word или DWord. У каждого объявления должна быть своя процедура верхнего уровня. Использовать такое имя можно только в процедуре, где есть собственное объявление.

Таблица ScalarScopes сопоставляется с полным набором объявлений, включая поля записей и элементы перечислений. Это сохраняет отказы при затенении, совпадении с глобальным объектом, типом или формальным параметром. Не разрешаются повтор в одной процедуре, ссылка на чужое имя из главного блока или третьей процедуры, дублирование указателя или записи, VAR, absolute, смена адреса и дополнительные обращения к указателю. Правила разрешения полей внутри WITH сохранены. [Поддерживаемые границы](../docs/WITH_SEMANTICS.md).

## Сравнение на ARM

[Проба](../tests/check_with_peer_locals.py) создаёт в `build/with-peer-locals` новые версии нейтрального примера [с независимыми процедурами](WITH_PEER_ROUTINES_2026-12-13.md). Для каждого порядка объявлений собираются контрольный вариант distinct и вариант homonyms. Внутри пары проверено, что исходники отличаются только тремя переименованиями в SamplePeer.

| Имя в контрольной SamplePeer | Имя в проверяемой SamplePeer | Тип в SamplePeer | Тип в StoreGrouped |
|---|---|---|---|
| LeftMask | sAVEDbYTE | Word | Byte |
| RightMask | SavedWide | Word | DWord |
| SavedToken | SavedHalf | DWord | Word |

Разные регистры букв в sAVEDbYTE и SavedByte проверяют нечувствительность к регистру. Во всех 128 вызовах SamplePeer на образ значение первой переменной превышает 255, третьей — 65 535. Ошибочное сужение до размера одноимённой переменной в StoreGrouped изменило бы результаты.

На каждый образ приходится 64 последовательности SamplePeer → StoreGrouped → SamplePeer. Первое выполнение до контрольной метки проверяет итоговый массив и аргументы StoreGrouped, второе отслеживает порядок входов и аргументы SamplePeer. В расчёте один вызов учитывается один раз. Подтверждены 2560 вызовов StoreGrouped и 5120 вызовов SamplePeer. Модель не зарегистрировала невыровненных обращений к RAM.

| Цель | Совпало пар BIN | Стек от запуска, Debug / Release, байт | SP mod 8 при входе | Начало rtlFingerprint |
|---|---:|---:|---:|---|
| STM32G030F6 | 4 | 108 / 88 | 0 | `275e36930dbfccc9` |
| STM32F103RB | 4 | 192 / 172 | 4 | `c3ae5367c5905b5e` |
| STM32F401CC | 4 | 192 / 172 | 4 | `d2f5c97c16ff3cc5` |
| STM32F767ZI | 4 | 192 / 172 | 4 | `82e855d6450c9481` |
| STM32H743VI | 4 | 192 / 172 | 4 | `82e855d6450c9481` |

Обе версии каждой пары собраны с одной и той же обновлённой compact RTL. Полные идентификаторы сверены с build-result.json. Сравнение выполнялось между свежими версиями одной пары. Условия выравнивания относятся к [внутреннему Pascal ABI, SD21](../docs/SEMANTIC_DECISIONS.md#sd21-внутренний-pascal-abi-и-выравнивание-стека).

### Дизассемблер

В G030F6 Debug, peer-first/homonyms, процедура SamplePeer сохраняет sAVEDbYTE и SavedWide через STRH по адресам 0x080000E0 и 0x080000EE. SavedHalf сохраняется через STR по 0x080000F6. Процедура StoreGrouped использует для SavedByte инструкцию STRB по 0x0800016E, для SavedHalf — STRH по 0x08000176, для SavedWide — STR по 0x0800017A. Обе процедуры обращаются к собственным переменным правильной разрядности.

В H743VI Release, owner-first/homonyms, по 0x080002B4–0x080002B8 сохранённые значения попадают в R5, R6 и R10. По 0x080002DA–0x080002E4 видны копирование Byte и Word и расширение Byte в Word. После сравнения с 128 выбор DWord выполняется через ITTEE CS.

## Как повторить

```powershell
python -B -m unittest discover -s tests -p test_with*.py
python -B -m unittest discover -s tests -p test_record*.py
python -B tests/check_with_peer_locals.py
```

Прошли 68 тестов WITH и 35 тестов записей. Сценарий сохраняет результат в `build/with-peer-locals/verified.json`. Повторно проверены SHA-256 входных файлов и всех 40 BIN. Исполнение проводилось в Unicorn. Аппаратных испытаний и запусков mikroPascal не было.

### Дополнительный перебор имён

На уровне перевода проверены все 27 сочетаний трёх разрешённых типов у одного имени в трёх процедурах и все шесть порядков этих процедур. Прошли 162 случая. Повторное объявление внутри любой из трёх процедур отклонено с MP021 во всех 486 вариантах. Для повтора этот фрагмент Python выполняется из корня проекта.

```python
from itertools import permutations, product
from compat.frontend import translate, CompatibilityError
import sys
sys.path.insert(0,'tests')
from test_with_peer_locals import SOURCE, PEER
start, stop = SOURCE.index('procedure Store'), SOURCE.index('begin\n  Other(10);')
preamble = SOURCE[:SOURCE.index('procedure Other')].replace('Seen:Word', 'Seen:DWord')
owner = SOURCE[start:stop].replace('Scratch:=B;', 'Scratch:=7;')
tail = 'procedure Tail; var Scratch:Word; begin Scratch:=3; Seen:=Scratch; end;\n'
main = SOURCE[stop:].replace('Store(1,2);', 'Store(1,2); Tail;')
ok = refused = 0
for kinds in product(('Byte','Word','DWord'), repeat=3):
    routines = (PEER.replace('Scratch:Byte;', f'Scratch:{kinds[0]};'),
                owner.replace('Scratch:Word;', f'Scratch:{kinds[1]};'),
                tail.replace('Scratch:Word;', f'Scratch:{kinds[2]};'))
    for order in permutations(routines):
        assert 'with Ptr^ do begin' in translate(preamble+''.join(order)+main)[0]
        ok += 1
        for position in range(3):
            duplicate = list(order)
            duplicate[position] = duplicate[position].replace('Scratch:', 'Scratch,sCRatch:', 1)
            try:
                translate(preamble+''.join(duplicate)+main)
            except CompatibilityError as error:
                assert error.code == 'MP021'
                refused += 1
            else:
                raise AssertionError(duplicate)
print('accepted',ok,'rejected duplicate',refused)
```
