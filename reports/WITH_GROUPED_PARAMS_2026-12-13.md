# Групповые параметры по значению в процедуре с WITH Ptr^, 13 декабря 2026

**Во всех десяти парах совпали BIN** при групповых и раздельных объявлениях. В 20 образах на пяти моделях ARM проверены 10 240 аргументов при входе и 19 220 итоговых значений. [Исходные данные, измерения и SHA-256](with-grouped-params-20261213.json).

## Как воспроизвести отказ

На ревизии d7c56e6 перевод [GroupedProbe.mpas](../tests/test_with_grouped_params.py) останавливался на MP021 в строке 10, столбце 11.

```pascal
program GroupedProbe;
type T=record Orig:Word;Mirror:Word;end;
     PT=^T;
procedure Store(A,B:Word);
var Item:T;
    Ptr:PT;
begin
  Item.Orig:=A;
  Ptr:=@Item;
  with Ptr^ do begin
    Mirror:=Orig;
  end;
  Item.Orig:=B;
end;
begin
  Store(1,2);
end.
```

Раздельное объявление `A:Word;B:Word` проходило. Добавление отдельного типа `TText=record Head:string[4];end;` перед заголовком процедуры с групповыми параметрами приводило к более ранней MP016 в строке 11, столбце 3. После исправления оба варианта проходят перевод.

## Правило разрешения имён

В `compat/with_scopes.py` прежняя проверка ожидала двоеточие после каждого имени параметра. Теперь для каждого имени группы проверяется единственное объявление, владелец, способ передачи и непосредственный тип по таблице ScalarScopes. Проверка уникальности распространяется и на одиночные параметры. Допустимы Byte, Word и DWord по значению, в том числе в смешанных группах. Исходный заголовок сохраняется.

Прежние [условия стабильной привязки](../docs/WITH_SEMANTICS.md) действуют. Обращения к параметрам внутри самого WITH остаются вне разрешённой формы. Проверены отказы при совпадении имён с полями, локальными и глобальными переменными, повторном объявлении, передаче VAR, CONST и OUT, появлении второго указателя или absolute, изменении адреса, вызове в теле и передаче указателя другой переменной.

## Исполнение ARM

[Проба](../tests/check_with_grouped_params.py) создаёт в `build/with-grouped-params` два исходника ASCII с окончаниями строк CRLF. Они отличаются только строкой 14. Одна версия содержит следующий заголовок, а вторая повторяет тип для каждого имени.

```pascal
procedure StoreGrouped(Offset,Lower,Upper:Word;First,Second:Byte;BeforeWide,AfterWide:DWord;Tag:Word);
```

Каждый образ вызывает процедуру 64 раза. Модель читает аргументы до исполнения первой инструкции процедуры. В R0–R3 проверяются Offset, Lower, Upper и First. В стеке по смещениям 0, 4, 8, 12 от входного SP проверяются Second, BeforeWide, AfterWide и Tag. Группа Byte проходит через границу между регистрами и стеком. Результат каждого вызова включает 11 полей записи, три сохранённых локальных значения и Tag. Дополнительно проверяется длина строки один раз на образ.

| Цель | Стек от запуска, Debug / Release, байт | Совпадение BIN, пар | Аргументов | Результатов |
|---|---:|---:|---:|---:|
| STM32G030F6 | 104 / 84 | 2 | 2048 | 3844 |
| STM32F103RB | 192 / 172 | 2 | 2048 | 3844 |
| STM32F401CC | 192 / 172 | 2 | 2048 | 3844 |
| STM32F767ZI | 192 / 172 | 2 | 2048 | 3844 |
| STM32H743VI | 192 / 172 | 2 | 2048 | 3844 |

В G030F6 Debug адрес входного SP сохраняется в R7. По 0x080000DA процедура читает Second инструкцией LDRB. По 0x080000DE и 0x080000E2 читаются два DWord, по 0x080000E6 инструкция LDRH загружает Tag. В первой версии теста чтение всех четырёх байтов для узкого значения ошибочно давало 0xA5A5A5FF вместо 0xFF. При чтении по объявленным типам все значения совпали. В JSON сохранены первые 16 байтов стека и заполнение промежутков. Для H743VI заполнение равно нулю, для четырёх других целей в этих байтах осталось 0xA5. На значение промежутков полагаться нельзя.

В H743VI Release регистр FP равен входному SP минус 4. Инструкции по 0x080002A4–0x080002B0 читают четыре аргумента стека с соответствующими смещениями. По 0x080002DA–0x080002E4 видны копирование Byte и Word и расширение Byte в Word. Сравнение с 128 и ITTEE CS выбирают одно из полей DWord по смещениям 12 и 16, результат записывается по смещению 20.

Во всех 1280 вызовах на входе SP mod 8 = 4. Это соответствует наблюдениям для [внутреннего Pascal ABI, SD21](../docs/SEMANTIC_DECISIONS.md#sd21-внутренний-pascal-abi-и-выравнивание-стека). Совместимость с внешним C ABI этой пробой не проверялась. Невыровненных обращений к RAM модель не зарегистрировала. Аппаратных испытаний и запусков mikroPascal не было.

## Повторная проверка

```powershell
python -B -m unittest discover -s tests -p test_with*.py
python -B -m unittest discover -s tests -p test_record*.py
python -B tests/check_with_grouped_params.py
```

Прошли 52 теста WITH и 35 тестов записей. Сценарий сохраняет результат в `build/with-grouped-params/verified.json`. Отдельно повторно проверены все SHA-256 входных данных и BIN, каждая пара BIN сопоставлена побайтно.

### Дополнительный перебор заголовков

На уровне перевода проверены все разбиения четырёх имён на последовательные группы с тремя разрешёнными типами. Прошли 192 заголовка по значению. В 624 вариантах с заменой одной группы на VAR получена MP021 на исходной каретке. Этот перебор не входит в число ARM-измерений. Для повтора выполните следующий фрагмент Python из корня проекта.

```python
from itertools import product
from compat.frontend import translate, CompatibilityError
import sys
sys.path.insert(0,'tests')
from test_with_grouped_params import SOURCE
source = SOURCE.replace('Orig:Word;Mirror:Word;', 'Orig:DWord;Mirror:DWord;')
source = source.replace('Store(1,2)', 'Store(InA,InB,InC,InD)')
passed=refused=0
for gaps in product((',', ';'), repeat=3):
    identifiers = 'A'+gaps[0]+'B'+gaps[1]+'C'+gaps[2]+'D'
    groups = identifiers.split(';')
    for types in product(('Byte', 'Word', 'DWord'), repeat=len(groups)):
        header=[g+':'+t for g,t in zip(groups,types)]
        declarations=' '.join('In'+name+':'+t+';' for g,t in zip(groups,types) for name in g.split(','))
        local=source.replace('procedure Store', 'var '+declarations+' procedure Store')
        probe=local.replace('A,B:Word', ';'.join(header))
        assert 'with Ptr^ do begin' in translate(probe)[0]
        passed+=1
        for position in range(len(groups)):
            bad=header.copy()
            bad[position]='var '+bad[position]
            try:
                translate(local.replace('A,B:Word',';'.join(bad)))
            except CompatibilityError as e:
                assert e.code=='MP021' and (e.line,e.column)==(10,11), (bad,e)
                refused+=1
            else:
                raise AssertionError(bad)
print('accepted',passed,'rejected VAR',refused)
```
