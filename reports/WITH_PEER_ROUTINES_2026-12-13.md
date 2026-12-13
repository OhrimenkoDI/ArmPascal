# WITH Ptr^ при независимых процедурах, 13 декабря 2026

Для обоих порядков объявления процедур совпали **20 480 входных аргументов и 26 900 результатов** в 20 образах на пяти моделях ARM. Перестановка изменила адреса процедур. В десяти парах блоки машинного кода каждой процедуры совпали побайтно. [Измерения и SHA-256](with-peer-routines-20261213.json).

## Исходный отказ

На ревизии ee596a1 [минимальный пример](../tests/test_with_peer_routines.py) без Other и её вызова проходил перевод. При добавлении независимой процедуры перед Store возникала MP021 в строке 15, столбце 11 файла PeerProbe.mpas.

```pascal
program PeerProbe;
type T=record Orig:Word;Mirror:Word;end;
     PT=^T;
var Seen:Word;
procedure Other(Value:Word);
begin
  Seen:=Value;
end;
procedure Store(A,B:Word);
var Item:T;
    Ptr:PT;
begin
  Item.Orig:=A;
  Ptr:=@Item;
  with Ptr^ do begin
    Mirror:=Orig;
  end;
  Seen:=Item.Mirror+B;
end;
begin
  Other(10);
  Store(1,2);
end.
```

Перестановка процедур переносила MP021 в строку 11, столбец 11. В исходном порядке при добавлении отдельного типа `TText=record Head:string[4];end;` перед разделом переменных срабатывала MP016 в строке 16, столбце 3. После исправления все три варианта переводятся.

## Границы проверки

Прежний код требовал ровно одну процедуру и искал первый BEGIN всей программы. Теперь `compat/with_scopes.py` определяет процедуру по положению WITH в таблице ScalarScopes. Объявления указателя и записи, присваивание адреса и всё тело WITH должны находиться в одной процедуре. Привязка `Ptr:=@Item;` по-прежнему обязательна непосредственно перед WITH.

Для каждой соседней процедуры отдельно проверяются заголовок и локальные объявления. Поддержаны прямые типы Byte, Word и DWord, в том числе в группах. Процедуры могут быть пустыми. Имена процедур, параметров и локальных переменных должны быть однозначными во всей программе. Вызовы каждой процедуры из главного блока разрешены. Прямые вызовы между разными процедурами пока исключены. Это ограниченное правило для одного WITH в самостоятельной программе. Общий анализ вызываемых функций и алиасов не выполняется.

Отрицательные тесты проверяют затенение имён в обоих порядках, VAR, CONST и OUT, дополнительный указатель, absolute, смену адреса, разделение объявления и использования между разными процедурами, вложенные и предварительные объявления. Старый пример с пустой `Another` перенесён в положительные тесты. В [прежнем отрицательном тесте](../tests/test_with_local_ptr.py) изменена только одна строка, теперь у Another есть параметр VAR. [Условия поддержки](../docs/WITH_SEMANTICS.md).

## Исполнение ARM

[Проба](../tests/check_with_peer_routines.py) формирует в `build/with-peer-routines` две версии GroupedParams.mpas на основе нейтрального генератора из предыдущего этапа. Исходники ASCII с окончаниями строк CRLF отличаются только порядком двух блоков объявлений. В `peer-first` первой объявлена SamplePeer, в `owner-first` первой идёт StoreGrouped с локальным указателем.

На каждый образ приходится 64 последовательности SamplePeer → StoreGrouped → SamplePeer. Проверены 1280 вызовов StoreGrouped с восемью аргументами и 2560 вызовов SamplePeer с четырьмя. Процедуры пишут в разные участки массива. На образ проверяются 960 значений StoreGrouped, длина строки и 384 результата SamplePeer.

Первое исполнение до контрольной метки проверяет массив, аргументы StoreGrouped на входе и выравнивание доступов к RAM. Второе исполнение трассирует порядок входов и четыре регистра R0–R3 для SamplePeer до последнего входа. Одни и те же вызовы не учитываются дважды.

| Цель | Стек от запуска, Debug / Release, байт | SP mod 8 на входе обеих процедур | Блок SamplePeer, Debug / Release, байт | Блок StoreGrouped, Debug / Release, байт |
|---|---:|---:|---:|---:|
| STM32G030F6 | 108 / 88 | 0 | 124 / 72 | 428 / 364 |
| STM32F103RB | 192 / 172 | 4 | 148 / 60 | 500 / 296 |
| STM32F401CC | 192 / 172 | 4 | 148 / 60 | 500 / 296 |
| STM32F767ZI | 192 / 172 | 4 | 148 / 60 | 500 / 296 |
| STM32H743VI | 192 / 172 | 4 | 148 / 60 | 500 / 296 |

В H743VI Release при порядке peer-first процедура SamplePeer начинается по адресу 0x08000298. По 0x0800029E, 0x080002A6 и 0x080002AA выполняются EORS с разными масками. Три результата записываются инструкциями STR. Вслед за ней по адресу 0x080002D4 начинается StoreGrouped. По 0x08000316–0x08000320 видны загрузка и запись Byte и Word, включая расширение Byte в Word. При обратном порядке StoreGrouped начинается по 0x08000298, а SamplePeer по 0x080003C0.

Невыровненных обращений к RAM в модели не обнаружено. Наблюдения относятся к внутренним вызовам Pascal, см. [SD21](../docs/SEMANTIC_DECISIONS.md#sd21-внутренний-pascal-abi-и-выравнивание-стека). Аппаратные испытания и сравнение с новым запуском mikroPascal не выполнялись.

## Повторная проверка

```powershell
python -B -m unittest discover -s tests -p test_with*.py
python -B -m unittest discover -s tests -p test_record*.py
python -B tests/check_with_peer_routines.py
```

Прошли 60 тестов WITH и 35 тестов записей. Сценарий сохраняет результат в `build/with-peer-routines/verified.json`. Отдельно повторно сверены SHA-256 входных файлов и всех двадцати BIN.

### Сравнение блоков после перестановки

Границы определяются адресами входа в обе процедуры и main. Сравнение включает константы и выравнивание между соседними точками входа. У всех проверенных целей Flash начинается с 0x08000000. Для повтора этот фрагмент Python выполняется из корня проекта после запуска ARM-пробы.

```python
from pathlib import Path
import json,re
root = Path('build/with-peer-routines')
data = json.loads((root/'verified.json').read_text())
blocks = {}
for row in data['rows']:
    case, target, profile = row['case'], row['target'], row['profile']
    folder = root/case/target/profile
    image = (folder/'GroupedParams.bin').read_bytes()
    listing = (folder/'GroupedParams.disasm.txt').read_text()
    main = int(re.search(r'(?m)^([a-f0-9]+) <main>:', listing).group(1),16)
    labels = sorted((int(row[name]['entry'],16), name) for name in ('peer','owner'))
    (a, first), (b, second) = labels
    assert a < b < main
    base = 0x08000000
    blocks[case,target,profile] = {first:image[a-base:b-base], second:image[b-base:main-base]}
for (case,target,profile),pair in blocks.items():
    if case == 'peer-first':
        other = blocks['owner-first',target,profile]
        print(target,profile,len(pair['peer']),len(pair['owner']),pair == other)
        assert pair == other
```

### Дополнительный перебор заголовков

Для четырёх параметров соседней процедуры проверены все разбиения на последовательные группы с тремя разрешёнными типами в обоих порядках объявления процедур. На уровне перевода приняты 384 допустимых варианта, отклонены MP021 все 1248 вариантов с одной группой VAR. Эти проверки учитываются отдельно от измерений ARM.

```python
from itertools import product
from compat.frontend import translate, CompatibilityError
import sys
sys.path.insert(0,'tests')
from test_with_peer_routines import SOURCE, SWAPPED, PEER
passed = refused = 0
for gaps in product((',', ';'), repeat=3):
    groups = ('P'+gaps[0]+'Q'+gaps[1]+'R'+gaps[2]+'S').split(';')
    for types in product(('Byte', 'Word', 'DWord'), repeat=len(groups)):
        header = [g+':'+t for g,t in zip(groups,types)]
        declarations = ' '.join('In'+n+':'+t+';' for g,t in zip(groups,types) for n in g.split(','))
        for source in (SOURCE, SWAPPED):
            local = source.replace('var Seen:Word;', 'var Seen:Word; '+declarations)
            local = local.replace('Other(10);', 'Other(InP,InQ,InR,InS);')
            def probe(params):
                return local.replace(PEER, 'procedure Other('+';'.join(params)+'); begin end;\n')
            assert 'with Ptr^ do begin' in translate(probe(header))[0]
            passed += 1
            for i in range(len(groups)):
                bad = header.copy()
                bad[i] = 'var '+bad[i]
                try:
                    translate(probe(bad))
                except CompatibilityError as error:
                    assert error.code == 'MP021'
                    refused += 1
                else:
                    raise AssertionError(bad)
print('accepted',passed,'rejected VAR',refused)
```
