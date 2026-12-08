"""Render measured comparisons, explicitly separating probes from full projects."""
import datetime
import hashlib
import json
from pathlib import Path
import subprocess

ROOT=Path(__file__).resolve().parents[1]


def main():
    def read(name,status='passed'):
        value=json.loads((ROOT/'reports'/name).read_text(encoding='utf-8'))
        if value['status']!=status:raise ValueError(name+' has not passed: '+value['status'])
        return value
    compiler_regression=None
    regression_name=next((name for name in ('serial-sbit-regressions.json','thumb-regressions.json','extraction-regressions.json') if (ROOT/'reports'/name).exists()),'extraction-regressions.json')
    if (ROOT/'reports'/regression_name).exists():
        compiler_regression=read(regression_name)
        assert compiler_regression['fpcSha256']==hashlib.sha256((ROOT/'fpc-arm/source/compiler/ppcrossarm.exe').read_bytes()).hexdigest()
        for path,digest in compiler_regression['sourceHashes'].items():
            assert digest==hashlib.sha256((ROOT/path).read_bytes()).hexdigest(),('Compiler regression source stale',path)
        for row in compiler_regression['reports']:
            assert row['reportSha256']==hashlib.sha256((ROOT/'reports'/row['report']).read_bytes()).hexdigest(),('Compiler regression report stale',row['report'])
        compiler_regression['jobs']=compiler_regression['reports']
    def regression_read(name):
        return compiler_regression if compiler_regression is not None else read(name)
    target=read('target-comparison.json')
    optimization=read('native-optimization.json') if (ROOT/'reports/native-optimization.json').exists() else None
    if optimization:
        assert optimization['baselineReportSha256']==hashlib.sha256((ROOT/'reports/target-comparison.json').read_bytes()).hexdigest(),'Optimization comparison is stale; rerun compare_native_optimization.py'
    sizes=read('code-size-comparison.json')
    cores=read('target-tests.json')
    corpus=json.loads((ROOT/'reports/corpus-matrix.json').read_text(encoding='utf-8'))
    def delta(a,b):return f'{(b/a-1)*100:+.1f}%'
    lines=['# Сравнительный отчёт ARM Pascal / mikroPascal','',
           '**Промежуточный проверенный результат. Разработка совместимости продолжается.**','',
           'Обновлено: '+datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')+'.',
           'Git на момент формирования: `'+subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()+'`.','',
           'Проверены вычислительные пробы на шести CPU. Восемь старых проектов сохранены',
           'в побайтовых копиях; их полная совместимость пока не достигнута. Ни один',
           'размер и показатель скорости ниже не выдаётся за результат полной старой программы.','',
           '## Условия сравнения','',
           '- Одинаковый исходный SpeedProbe и неизменённый модуль uCRC32: CRC32 по 256 байтам и 256 преобразований LongWordToHex.',
           '- Три набора: нули, единицы, смешанные значения. Входные данные записываются при исполнении, чтобы исключить свёртку вычислений компилятором.',
           '- CRC проверяется независимым zlib.crc32, весь HEX-выход — Python-эталоном. Все проверки прошли.',
           '- ARM Pascal: FPC 3.2.2, компактная RTL, Debug -O-, Release -O2, soft-float ABI. Здесь измеряется только целочисленный код.',
           '- mikroPascal: локальная копия установленного компилятора, базовые флаги -RA -MSF -DBG -LHF -BIN -fo16, определения и библиотеки соответствующего CPU. Явные -O и -SSA указаны в отдельном сравнении ниже.',
           '- Flash — длина BIN с векторами, константами, startup, RTL и выравниванием, без DWARF. RAM — статический отчёт MikroE / выделенная область .data+.bss FPC; стек приведён отдельно.',
           '- Число инструкций и обращений к данным измерено эмулятором. Время, такты, Flash wait states, кэши, DMA и периферия не измерены.',
           '- Для M7 распределение RAM отличается: MikroE использует свои определения, ARM Pascal — SRAM1/2 F767 или AXI SRAM H743. Поэтому аппаратное ускорение из этих чисел вывести нельзя.',
           '- Подсчёт начинается на входе в процедуру и заканчивается перед возвратом в вызывающий код. Вложенные вызовы включены; startup и вызывающая инструкция BL исключены.','',
           'Компилятор ARM Pascal SHA-256: `'+target['fpcSha256']+'`.',
           'Эмулятор: официальный Unicorn `'+target['emulator']['upstreamRevision']+'`,',
           'исправление обработки Thumb IT с memory hooks; SHA DLL: `'+target['emulator']['dllSha256']+'`.','',
           '## Базовое сравнение без SSA: размер и память','',
           'Все числа в байтах; изменение Flash — Release относительно mikroPascal.','',
           '| CPU | Mikro Flash | Debug Flash | Release Flash | Изменение | Mikro RAM | Release RAM |',
           '|---|---:|---:|---:|---:|---:|---:|']
    if compiler_regression:
        at=lines.index('## Условия сравнения')
        lines[at:at]=[f"В этом этапе заново выполнены{compiler_regression['summary']['reports']} заданий, перечисленных в [актуальном манифесте]({regression_name}). Остальные разделы сохраняют ранее полученные измерения; они не являются новым прогоном текущего компилятора. Аппаратные результаты и моделирование разделены в исходных отчётах.", '']
    if optimization:
        section=['## Сравнение с лучшим проверенным режимом mikroPascal','',
                 'Дополнительно выполнены **48 сборок и 144 исполнения** mikroPascal:',
                 'уровни 0–5, с SSA и без, на G030F6/F401CC/F767ZI/H743VI.',
                 'Все варианты дали правильные CRC и HEX на трёх наборах. Образы ARM Pascal',
                 'из базового сравнения проверены по SHA и повторно исполнены.',
                 'На этих конкретных пробах уровни 1–5 совпали по измеренным размерам',
                 'и числу инструкций; лучший результат получен с SSA. Ниже выбран O5-SSA',
                 '(`-O11111115 -SSA`). ARM Pascal — текущий Release (`-O2`).','',
                 '**Уточнение:** на G030 CRC у ARM Pascal требует больше инструкций,',
                 'чем у mikroPascal с SSA. Прежнее преимущество относилось к режиму без SSA.',
                 'HEX остаётся выгоднее у ARM Pascal. На M4/M7 оба участка требуют меньше',
                 'инструкций ARM Pascal, но общий BIN больше. Это по-прежнему не время на плате.','',
                 '| CPU | Mikro O5-SSA BIN | ARM Release BIN | Изменение BIN | CRC, Mikro / ARM | Изменение CRC | HEX, Mikro / ARM | Изменение HEX |',
                 '|---|---:|---:|---:|---:|---:|---:|---:|']
        for name,row in optimization['targets'].items():
            m=row['nativeProfiles']['O5-SSA'];r=row['armPascalRelease']
            a,b=[p['datasets']['mixed']['counters'] for p in (m,r)]
            crc1,crc2=a['crcKernel']['instructions'],b['crcKernel']['instructions']
            hex1,hex2=a['hexKernel']['instructions'],b['hexKernel']['instructions']
            section.append(f"| {name} | {m['flashBinBytes']} | {r['flashBinBytes']} | {delta(m['flashBinBytes'],r['flashBinBytes'])} | {crc1} / {crc2} | {delta(crc1,crc2)} | {hex1} / {hex2} | {delta(hex1,hex2)} |")
        section+=['','Статическая RAM mikroPascal во всех этих вариантах — 3345 байт;',
                  'ARM Pascal — 3484 на G030 и 3480 на M4/M7. SSA не уменьшила RAM этой пробы.',
                  'Перебор оптимизаций F401RC/RE отдельно не выполнялся: для семейства F401',
                  'здесь показан измеренный F401CC. В базовой матрице все три проверены.',
                  'Полный перебор настроек: [native-optimization.json](native-optimization.json).','']
        index=lines.index('## Базовое сравнение без SSA: размер и память')
        lines[index:index]=section
    for name,row in target['targets'].items():
        m,d,r=[row['builds'][p] for p in ['mikroPascal','debug','release']]
        lines.append(f"| {name} | {m['flashBinBytes']} | {d['flashBinBytes']} | {r['flashBinBytes']} | {delta(m['flashBinBytes'],r['flashBinBytes'])} | {m['staticRamBytes']} | {r['staticRamBytes']} |")
    lines+=['','## Базовое сравнение без SSA: выполненные инструкции','',
            'Смешанный набор. CRC и HEX включают цикл и запись результатов.',
            'Знак минус означает меньше инструкций, а не измеренный процент ускорения.','',
            '| CPU | CRC Mikro | CRC Release | Изменение | HEX Mikro | HEX Release | Изменение |',
            '|---|---:|---:|---:|---:|---:|---:|']
    for name,row in target['targets'].items():
        m,r=[row['builds'][p]['datasets']['mixed']['counters'] for p in ['mikroPascal','release']]
        a,b=m['crcKernel']['instructions'],r['crcKernel']['instructions']
        c,d=m['hexKernel']['instructions'],r['hexKernel']['instructions']
        lines.append(f'| {name} | {a} | {b} | {delta(a,b)} | {c} | {d} | {delta(c,d)} |')
    lines+=['','Отдельные вызовы библиотечных функций, обращения к данным и наблюдаемый стек:',
            'представлены M0+ и M4; M7 в этих целочисленных пробах совпадает с M4.',
            'Чтения включают стек и загрузки констант; это события доступа, не шинные транзакции.','',
            '| CPU | Реализация | Процедура | Инструкции/вызов | Чтения/вызов | Записи/вызов | Стек, байт |',
            '|---|---|---|---:|---:|---:|---:|']
    for name in ['STM32G030F6','STM32F401CC']:
        for profile in ['mikroPascal','debug','release']:
            counters=target['targets'][name]['builds'][profile]['datasets']['mixed']['counters']
            for key in ['crcRoutine','hexRoutine']:
                c=counters[key];n=c['calls']
                lines.append(f"| {name} | {profile} | {key} | {c['instructions']/n:g} | {c['dataReads']/n:g} | {c['dataWrites']/n:g} | {c['observedStackBytes']} |")
    lines+=['','Стек — максимальная наблюдавшаяся разница SP от входа в процедуру на этих',
            'данных; это не доказанный худший случай. Счётчик отдельных процедур вложен',
            'в счётчик полного вычислительного участка: складывать их нельзя.','',
            '## Дополнительные пробы G030: mikroPascal без SSA','',
            '| Программа | Mikro Flash / RAM | Debug Flash / RAM | Release Flash / RAM |',
            '|---|---:|---:|---:|']
    for name,row in sizes['programs'].items():
        cells=[]
        for p in ['mikroPascal','debug','release']:
            b=row[p];ram=b.get('staticRamReportedBytes',b.get('staticRamAllocatedBytes'))
            cells.append(f"{b['flashBinBytes']} / {ram}")
        lines.append('| '+name+' | '+' | '.join(cells)+' |')
    lines+=['','Пустой пример показывает базовые расходы RTL. TypeProbe проверяет также',
            '64-битные и вещественные операции; его размер нельзя переносить на все программы.',
            'LegacyCrcProbe в этой таблице сохраняет исходное поведение; отдельно проверено',
            'явное исправление crc32-bounds (Release G030: 3685 Flash / 332 RAM).','',
            '## Object Pascal и проверка CPU','',
            '72 сборки и исполнения: шесть CPU × Debug/Release × шесть проб.',
            'Пройдены классы, наследование, виртуальные методы, деструкторы, heap,',
            'исключения, try/finally, управляемые строки и массивы, init/finalization.',
            'mikroPascal не поддерживает этот же Object Pascal пример; прямое сравнение',
            'его размера и скорости с отсутствующим эквивалентом не проводится.','',
            '| CPU | ООП Release Flash | Статическая RAM с резервом heap | Наблюдавшийся стек |',
            '|---|---:|---:|---:|']
    for name,row in cores['targets'].items():
        b=row['builds']['release-RuntimeProbe']
        lines.append(f"| {name} | {b['flashBytes']} | {b['ramBytes']} | {b['execution']['observedStackBytes']} |")
    lines+=['','## Совместимость и ограничения','',
            '- 53 из 55 значений TypeProbe совпадают с mikroPascal. Нестандартный Boolean с сырым значением 2 имеет другое not; результат ошибочного старого UInt64 shr 32 намеренно не воспроизводится.',
            '- Совпадение размеров типов не доказывает совместимость ABI, продвижения всех выражений или закрытых .emcl.',
            '- Исследование Char: в эксперименте с Byte и кодами литералов совпали 22/24 значения на шести CPU. SizeOf(Char+1) и апостроф отличаются; этот перевод НЕ включён в основной адаптер. Данные: character-investigation.json.',
            '- Именованные строки и цепочки псевдонимов между модулями, typed var, N+1/индекс 0/сохранение хвоста проверены по 24 значениям на шести CPU в Debug/Release: string-alias-tests.json. Независимые строки рядом с числовыми записями проверены отдельно: record-string-tests.json.',
            '- Строковые поля именованных записей, вложенные типизированные пути и var-параметры: 34 нативных совпадения на шести CPU × Debug/Release. Массивы/указатели/with и импорт переменных записей остаются ограничениями; защита with консервативна для всего проекта со строковыми записями.',
            '- Константная конкатенация ASCII-литералов и #1..#127 (например, CR/LF): 31 совпадение на шести CPU × Debug/Release, включая длину 255. Переменные/поля с фиксированной входной ёмкостью: отдельно 45 совпадений, 2..16 частей, результат до 255 байт, проверки границ до записи.',
            '- Безразмерные входы var string в конкатенации отклоняются: нативные пробы с одинаковыми и разными буферами дают сбой на всех CPU. В листинге временная строка занимает SP без выделения памяти; данные в concat-alias-investigation.json. Фиксированные входы, в том числе var-алиасы, проверены.',
            '- Прямые array[N]ofchar буферы N+1, WordToStr (ширина 5) и Ltrim (только пробел32): 48 совпадений на шести CPU × Debug/Release. Индексированные Char ограничены явным byte-чтением и записью числового байта; общая арифметика Char не включена.',
            '- Полные проекты блокируют строки в сложных структурах, sbit/volatile/размещение, обработчики прерываний и библиотеки. Условные директивы, PLD и include числовых констант уже проверены. Для восьми прямых include созданы отдельные копии внешних файлов; прочие зависимости ещё не полностью разрешены.',
            '- Эти тесты не прошивают платы. Аппаратные измерения для новых CPU не проводились; периферия и механика не проверены.',
            '- Состояние каждой исходной конфигурации и диагностика находятся в corpus-matrix.json. Прохождение отдельных модулей адаптером не означает успешной сборки проекта.','',
            '| Проект / конфигурация | CPU | Модули приняты / проверены | Полная сборка |',
            '|---|---|---:|---|']
    for project in corpus['projects']:
        for config in project['configurations']:
            lines.append(f"| {project['id']} / {config['project']} | {config['target']} | {config['frontendAccepted']} / {config['sourceModules']} | Не достигнута |")
    concat_path=ROOT/'reports/variable-concat-tests.json'
    if concat_path.exists():
        concat=read('variable-concat-tests.json')
        native_concat=json.loads((ROOT/'reports/variable-concat-oracle.json').read_text(encoding='utf-8'))
        assert native_concat['status']=='passed native observation'
        assert concat['oracleSha256']==hashlib.sha256((ROOT/'reports/variable-concat-oracle.json').read_bytes()).hexdigest()
        lines+=['','## Дополнительная проба конкатенации переменных','',
                'VariableConcatProbe: 45 совпадающих значений, включая self-concat, var-алиасы,',
                '16 частей и результат 255 байт. MikroPascal — базовые флаги без явных O/SSA;',
                'ARM Pascal — Release O2 с проверками входов и 256-байтным временным буфером.',
                'Flash/RAM относятся ко всей пробе. Стек наблюдён при исполнении пробы,',
                'а не доказан как верхняя граница. Дополнительные проверки увеличивают расходы.',
                'Скорость этой пробы не сравнивается: счётчики JSON включают startup.','',
                '| CPU | Mikro Flash / RAM / стек | ARM Release Flash / RAM / стек |',
                '|---|---:|---:|']
        for name,m in native_concat['targets'].items():
            r=concat['targets'][name+'-release']
            lines.append(f"| {name} | {m['flashBytes']} / {m['staticRamBytes']} / {m['execution']['observedStackBytes']} | {r['flashBytes']} / {r['staticRamBytes']} / {r['execution']['observedStackBytes']} |")
    direct_path=ROOT/'reports/direct-char-buffer-tests.json'
    if direct_path.exists():
        direct=read('direct-char-buffer-tests.json')
        lines+=['','## Проба Char-буферов, WordToStr и Ltrim','',
                '48 совпадений, в том числе формирование ответа ServoEEPROM через отдельный',
                'модуль. Это тест строки ответа, а не сборка всего проекта или проверка USB/PWM.',
                'MikroPascal — базовые флаги без явных O/SSA; ARM Pascal — Release O2.',
                'Наблюдаемый стек относится к этой пробе. Скорость отдельно не измерялась.','',
                '| CPU | Mikro Flash / RAM | ARM Release Flash / RAM / стек |',
                '|---|---:|---:|']
        for name,row in direct['targets'].items():
            r=row['profiles']['release']
            lines.append(f"| {name} | {row['nativeFlashBytes']} / {row['nativeStaticRamBytes']} | {r['flashBytes']} / {r['staticRamBytes']} / {r['execution']['observedStackBytes']} |")
    word_path=ROOT/'reports/word-format-comparison.json'
    if word_path.exists():
        word=read('word-format-comparison.json')
        deployed=read('word-format-production.json')
        assert deployed['comparisonSha256']==hashlib.sha256(word_path.read_bytes()).hexdigest()
        assert deployed['runtimeSha256']==hashlib.sha256((ROOT/'compat/runtime/MikroStrings.pas').read_bytes()).hexdigest(),'Word formatting runtime changed; revalidate production'
        lines+=['','## WordToStr: проверка диапазона и оптимизация','',
                'Во всех 30 сборках проверены 65 536 значений Word: 6 нативных сборок и',
                'два алгоритма ARM Pascal × Debug/Release × 6 CPU. FNV32 всего потока',
                'сравнен с независимым Python-эталоном; хвост выходного буфера сохранён.',
                'Обычные сборки с внедрённым алгоритмом побайтово совпадают с проверенными.',
                'Значения 0,1,9,10,99,100,999,1000,9999,10000,65535 подаются при исполнении.',
                'Инструкции суммируются только внутри 11 вызовов преобразования; startup,',
                'хеширование и вызывающий BL исключены. Это не такты и не время на плате.',
                'MikroPascal использует базовые флаги, без отдельного поиска O/SSA для этой пробы.',
                'Flash и RAM относятся ко всей небольшой программе; стек — только процедуре',
                'и её вложенным вызовам, наблюдённый на указанной выборке.','',
                '| CPU | Mikro Flash / RAM / инструкции / стек | ARM до: Flash / RAM / инструкции / стек | ARM теперь: Flash / RAM / инструкции / стек |',
                '|---|---:|---:|---:|']
        for name,row in word['targets'].items():
            cells=[]
            for entry in [row['native'],row['variants']['division-release'],row['variants']['reciprocal-release']]:
                counters=entry['sample']['counters']
                cells.append(f"{entry['flashBytes']} / {entry['staticRamBytes']} / {counters['instructions']} / {counters['observedStackBytes']}")
            lines.append('| '+name+' | '+' | '.join(cells)+' |')
        lines+=['',
                'Внедрён точный для Word алгоритм: q=(LongWord(value)*52429) shr 19,',
                'остаток=value-q*10. Произведение помещается в 32 бита. На G030 это',
                'устраняет вызовы программного деления: Flash −2148 байт, RAM −372 байта,',
                'инструкций на выборке −89,2% относительно предыдущей реализации.',
                'На M4/M7 инструкций −3,6%, но Flash и наблюдаемый стек +4 байта.',
                'Нативная библиотека M4/M7 остаётся меньше и требует меньше инструкций.',
                'Проверка ёмкости перед записью сохранена: переполнение завершается Halt(201).']
    ascii_path=ROOT/'reports/ascii-tests.json'
    if ascii_path.exists():
        ascii_report=read('ascii-tests.json')
        lines+=['','## ASCII и разбор числа из ServoEEPROM','',
                '40 наблюдений совпали с mikroPascal на шести CPU × Debug/Release.',
                'В тестовый модуль побайтово скопировано тело CLI6ReadWord из снимка uCLI6;',
                'проверены 12 случаев: пустота, неверные символы, смещение начала, ведущие нули,',
                '65535 и переполнение. SHA исходного снимка закреплён в tests/run_ascii.py.',
                'Это исполнение настоящей функции проекта, но не полный uCLI6 и не USB/PWM.',
                'Поддержаны byte(ASCII/#0..255) и простые сравнения/записи литералов в',
                'элементы известных строк. Общий scalar Char, апостроф и не-ASCII не включены.',
                'Размер всей пробы ниже; скорость парсера отдельно не измерялась.','',
                '| CPU | Mikro Flash / RAM | ARM Release Flash / RAM |',
                '|---|---:|---:|']
        for name,row in ascii_report['targets'].items():
            r=row['profiles']['release']
            lines.append(f"| {name} | {row['nativeFlashBytes']} / {row['nativeStaticRamBytes']} | {r['flashBytes']} / {r['staticRamBytes']} |")
    cli_path=ROOT/'reports/cli-module-tests.json'
    if cli_path.exists():
        cli=read('cli-module-tests.json')
        chars=read('scalar-char-tests.json')
        lines+=['','## Полный модуль uCLI6 с тестовым транспортом','',
                'Неизменённый uCLI6 из копии ServoEEPROM собран и исполнен на шести CPU',
                'в Debug/Release. 20 сценариев / 80 наблюдений совпали с mikroPascal и',
                'независимым эталоном ответов: команды, границы, неверный ввод, CR/LF,',
                'команды по частям, два запроса в пакете, слишком длинная строка и отказ записи.',
                'USB и PWM/Flash заменены явно обозначенными тестовыми модулями в памяти.',
                'Поэтому это проверка логики полного модуля, а не аппаратуры или всего проекта.',
                'Отдельно все 256 значений проходят через Char-функцию, сравнения и запись',
                'в строковый буфер. Char сохраняется как AnsiChar; общая арифметика отклоняется.',
                'Нативные флаги базовые, ARM Pascal Release O2. Размер включает обвязку.',
                'Стек ARM наблюдён при исполнении всей пробы; время обработки команд не измерено.','',
                '| CPU | Mikro Flash / RAM | ARM Release Flash / RAM / стек |',
                '|---|---:|---:|']
        for name,row in cli['targets'].items():
            r=row['profiles']['release']
            lines.append(f"| {name} | {row['nativeFlashBytes']} / {row['nativeStaticRamBytes']} | {r['flashBytes']} / {r['staticRamBytes']} / {r['execution']['observedStackBytes']} |")
    pointer_path=ROOT/'reports/pointer-tests.json'
    if pointer_path.exists():
        pointers=read('pointer-tests.json')
        lines+=['','## Указатели: параметры и возвращаемые значения','',
                '23 наблюдения совпали на шести CPU × Debug/Release. Проверены Byte, Word,',
                'DWord и старый 16-битный Integer: чтение/запись, шаг Inc/Dec, возврат,',
                'передача указателя через var, именованный alias и размещение поля в записи.',
                'Анонимные типы параметров получают именованный эквивалент FPC.',
                'Процедурные типы/callback ABI и MMIO этим тестом не подтверждаются.',
                'Размер включает весь тест; скорость отдельно не измерялась.','',
                '| CPU | Mikro Flash / RAM | ARM Release Flash / RAM |',
                '|---|---:|---:|']
        for name,row in pointers['targets'].items():
            r=row['profiles']['release']
            lines.append(f"| {name} | {row['nativeFlashBytes']} / {row['nativeStaticRamBytes']} | {r['flashBytes']} / {r['staticRamBytes']} |")
    cli_pwm_path=ROOT/'reports/cli-pwm-tests.json'
    if cli_pwm_path.exists():
        cli_pwm=read('cli-pwm-tests.json')
        pwm=read('pwm-module-tests.json')
        cli_speed=read('cli-pwm-speed.json')
        assert cli_speed['baselineSha256']==hashlib.sha256(cli_pwm_path.read_bytes()).hexdigest(),'CLI speed comparison is stale'
        lines+=['','## Два настоящих модуля вместе: CLI + PWM','',
                'Побайтовые копии uCLI6 и uPWM из ServoEEPROM работают совместно:',
                '20 сценариев / 80 совпадений на шести CPU × Debug/Release. Отдельно uPWM',
                'прошёл 12 сценариев / 108 наблюдений: пустое сохранение, сигнатура,',
                'чередование 1850/1150 при запуске, выключение, отказы чтения и записи.',
                'Тестовыми остаются только USB-транспорт, Flash и Timer; реальные импульсы,',
                'DMA, задержки записи, износ Flash и потеря питания не проверены.',
                'Сохранено поведение исходника: PWMSet применяет значение до FlashWrite.',
                'При отказе записи возвращается ошибка, но текущее значение уже изменено.',
                'Это отличается от прежнего простого PWM-макета в отдельном CLI-тесте;',
                'совместный тест проверяет именно фактическую логику двух модулей.','',
                'Ниже mikroPascal с -O11111115 -SSA и ARM Pascal Release O2.',
                'Все результаты снова проверены после включения SSA. Базовые флаги,',
                'Debug и отдельные 20 вызовов также сохранены в cli-pwm-speed.json.',
                'Подсчёт внутри CLI6Process включает вложенные вызовы и модели периферии;',
                'startup, подготовка входов, тестовый хеш и вызывающий BL исключены.',
                'Flash/RAM — вся программа с обвязкой. Стек — максимум внутри измеренных вызовов.',
                'Это число инструкций, а не аппаратные такты или время.','',
                '| CPU | Mikro O5+SSA Flash / RAM | ARM Flash / RAM | Mikro инструкции / стек | ARM инструкции / стек |',
                '|---|---:|---:|---:|---:|']
        for name,row in cli_pwm['targets'].items():
            r=row['profiles']['release'];m=cli_speed['targets'][name]['native-o5-ssa']
            a=cli_speed['targets'][name]['release']['totals'];b=m['totals']
            lines.append(f"| {name} | {m['flashBytes']} / {m['staticRamBytes']} | {r['flashBytes']} / {r['staticRamBytes']} | {b['instructions']} / {b['observedStackBytes']} | {a['instructions']} / {a['observedStackBytes']} |")
        lines+=['','ARM Pascal исполняет на этой выборке на 3,2% меньше инструкций на G030',
                'и на 4,0% меньше на M4/M7, однако использует больше RAM, стека и обращений',
                'к данным. По этим числам нельзя заключать, что он быстрее на аппаратуре.',
                'На G030 Flash больше на 509 байт; на F401 меньше на 575 байт.','',
                '| Ядро | Mikro чтения / записи данных | ARM чтения / записи данных |',
                '|---|---:|---:|']
        for name,label in [('STM32G030F6','M0+'),('STM32F401CC','M4/M7')]:
            row=cli_speed['targets'][name];m=row['native-o5-ssa']['totals'];a=row['release']['totals']
            lines.append(f"| {label} | {m['dataReads']} / {m['dataWrites']} | {a['dataReads']} / {a['dataWrites']} |")
    char_storage_path=ROOT/'reports/char-storage-tests.json'
    if char_storage_path.exists():
        storage=read('char-storage-tests.json')
        lines+=['','## Char-массивы с диапазонами и поля записей','',
                '32 совпадения на шести CPU × Debug/Release: размер, смещения, вложенные',
                'типизированные пути, var-record между модулями, хвост, копирование записи',
                'и строковые операции. array[0..6]ofchar занимает8 байт, включая нуль;',
                'byte-массив того же диапазона —7. Тип поля сохраняет защиту от неподтверждённой',
                'Char-арифметики. Record constants пока не включены; ненулевые начала проверены ниже.',
                'Размер включает всю пробу; native использует базовые флаги без поиска O/SSA.',
                'Скорость этой пробы отдельно не измерялась.','',
                '| CPU | Mikro Flash / RAM | ARM Release Flash / RAM |',
                '|---|---:|---:|']
        for name,row in storage['targets'].items():
            r=row['profiles']['release']
            lines.append(f"| {name} | {row['nativeFlashBytes']} / {row['nativeStaticRamBytes']} | {r['flashBytes']} / {r['staticRamBytes']} |")
    char_alias_path=ROOT/'reports/char-alias-tests.json'
    if char_alias_path.exists():
        char_alias=read('char-alias-tests.json')
        lines+=['','## Именованные Char-буферы и ненулевые границы','',
                '38 наблюдений совпали на шести CPU × Debug/Release: aliases и цепочки типов,',
                'поля записей, VAR между модулями, сохранение индексов, копирование и конкатенация.',
                'Проверены нижние границы 1, 2, 32768 и 65534, терминатор по индексу 65535,',
                'SizeOf типа с ёмкостью 65534 (без выделения такого буфера на G030).',
                'Несовпадающие границы или ёмкости VAR-аргумента FPC отклоняет; mikroPascal',
                'их принимает. Это ограничение совместимости, а не исправление исходного проекта.',
                'Размер всей пробы; native с базовыми флагами. Отдельная скорость не измерялась.','',
                '| CPU | Mikro Flash / RAM | ARM Release Flash / RAM |',
                '|---|---:|---:|']
        for name,row in char_alias['targets'].items():
            r=row['profiles']['release']
            lines.append(f"| {name} | {row['nativeFlashBytes']} / {row['nativeStaticRamBytes']} | {r['flashBytes']} / {r['staticRamBytes']} |")
    char_elements_path=ROOT/'reports/char-element-tests.json'
    if char_elements_path.exists():
        elements=read('char-element-tests.json')
        lines+=['','## Типизированные элементы Char и результат функции','',
                'Все256 значений проходят Char-массив, скалярный Char, поле записи и результат',
                'Char-функции; ещё10 значений проверяют явное сужение DWord через char(...).',
                '16 наблюдений совпали на шести CPU в Debug/Release. Перед чтением в Char',
                'восстанавливается AnsiChar, перед записью в буфер — его порядковый байт.',
                'По-прежнему отклоняется неподтверждённая арифметика Char. Нельзя считать',
                'этот тест проверкой USB: следующий барьер полного модуля — callbacks.',
                'Повтор: python tests/run_char_elements.py; реальные проверки CLI также прошли.']
    scalar_path=ROOT/'reports/scalar-array-tests.json'
    if scalar_path.exists():
        scalar=read('scalar-array-tests.json')
        lines+=['','## Фиксированные скалярные массивы и реальный CRC16','',
                'Поддержаны array[N] of byte/word/dword/integer и фиксированные VAR-параметры.',
                '23 наблюдения совпали на шести CPU × Debug/Release: ёмкость, выравнивание,',
                'константы, aliases, поля и изменение через другой модуль. Несовпадающие размеры',
                'аргумента отклоняются FPC; mikroPascal разрешает их, что проверено отдельно.',
                'Передача по значению/const и callback ABI пока не включены.','']
        crc=read('crc16-tests.json');crc_speed=read('crc16-speed.json')
        assert crc_speed['baselineSha256']==hashlib.sha256((ROOT/'reports/crc16-tests.json').read_bytes()).hexdigest(),'CRC16 comparison is stale'
        lines+=['Две неизменённые версии uCRC16 из Aero15t и GOZ-G2T исполнены на шести CPU.',
                'GOZ-Window содержит побайтово ту же версию, что GOZ-G2T. Проверены 55 результатов',
                'на сборку: длины 0,1,2,9,16,31,64,99,100, три набора данных и 123456789.',
                'Совпали native, FPC и независимый побитовый эталон. Это модульные тесты,',
                'без периферийных моделей. Эта проба не проверяет большие длины и выход за входной массив;',
                'отдельное исследование границ и явное исправление описаны ниже.',
                'Таблицы ниже для Aero15t; GOZ даёт те же счётчики на этом наборе длин.',
                'Размер включает всю пробу. mikroPascal -O11111115 -SSA сравнивается с FPC Release -O2.',
                'Полного перебора нативных флагов для этой пробы не было.','',
                '| CPU | Mikro O5+SSA Flash / RAM | ARM Release Flash / RAM |',
                '|---|---:|---:|']
        for name,row in crc['projects']['Aero15t']['targets'].items():
            a=row['profiles']['release'];m=crc_speed['projects']['Aero15t'][name]['native-o5-ssa']
            lines.append(f"| {name} | {m['flashBytes']} / {m['staticRamBytes']} | {a['flashBytes']} / {a['staticRamBytes']} |")
        lines+=['','Измерены только вход→возврат crc16 (28 вызовов) и crc161 (27 вызовов),',
                'включая пролог/эпилог. Startup, подготовка входов, запись результата и caller BL исключены.',
                'Сумма инструкций ниже, но стек и обращения к памяти больше; это не измерение тактов',
                'или времени на плате. Debug и каждый вызов сохранены в JSON.','',
                '| CPU | Функция | Инструкции Mikro → ARM | Изменение | Стек Mikro → ARM, байт |',
                '|---|---|---:|---:|---:|']
        for name,label in [('STM32G030F6','M0+'),('STM32F401CC','M4/M7')]:
            row=crc_speed['projects']['Aero15t'][name]
            for routine in ['crc16','crc161']:
                m=row['native-o5-ssa']['totals'][routine];a=row['release']['totals'][routine]
                lines.append(f"| {label} | {routine} | {m['instructions']} → {a['instructions']} | {delta(m['instructions'],a['instructions'])} | {m['observedStackBytes']} → {a['observedStackBytes']} |")
        lines+=['','| CPU | Функция | Чтения / записи Mikro | Чтения / записи ARM |','|---|---|---:|---:|']
        for name,label in [('STM32G030F6','M0+'),('STM32F401CC','M4/M7')]:
            row=crc_speed['projects']['Aero15t'][name]
            for routine in ['crc16','crc161']:
                m=row['native-o5-ssa']['totals'][routine];a=row['release']['totals'][routine]
                lines.append(f"| {label} | {routine} | {m['dataReads']} / {m['dataWrites']} | {a['dataReads']} / {a['dataWrites']} |")
    fix_path=ROOT/'reports/crc16-count-fix-tests.json'
    if fix_path.exists():
        fix=read('crc16-count-fix-tests.json')
        investigation=json.loads((ROOT/'reports/crc16-boundary-investigation.json').read_text())
        assert investigation['status']=='passed investigation'
        lines+=['','## Найденный дефект CRC16 и явное исправление','',
                'В точной версии uCRC16 из Aero15t указательный crc161 принимает длину Word,',
                'но использует Integer в цикле. На проверенных длинах 32769,65534,65535',
                'исходный модуль возвращает FFFF, не прочитав ни одного входного байта.',
                'Это одинаково воспроизводят mikroPascal baseline/O5+SSA и FPC Debug/Release.',
                'Длины вплоть до32768 включительно на проверенных входах обработаны правильно.',
                '248 исполнений закрепляют поведение исходника; большие входы пропущены там,',
                'где для них недостаточно RAM с резервом под стек.','',
                'Флаг `--fix crc16-word-count` применим только к версии с закреплённым SHA-256.',
                'Он расширяет счётчик и size перед вычитанием1 до LongInt и явно пропускает нулевую длину.',
                'Без флага старое поведение сохраняется; оригинальный файл не изменяется.',
                '186 исполнений исправленной версии совпали с независимым CRC и исправленной',
                'приватной копией, собранной mikroPascal O5+SSA. Ещё55 прежних сценариев на каждом',
                'CPU/профиле прошли без изменений. Исправление не проверяет длину памяти за указателем.',
                'Приведённые выше измерения скорости относятся к исходному модулю, без этого флага.','',
                '| CPU | Наибольшая проверенная длина после исправления | Release Flash / RAM граничной пробы |',
                '|---|---:|---:|']
        for name,row in fix['targets'].items():
            a=row['release'];maximum=max(c['count'] for c in a['cases'] if c.get('correct'))
            lines.append(f"| {name} | {maximum} | {a['flashBytes']} / {a['staticRamBytes']} |")
        lines+=['','Для проверенного шаблона данных исправленный CRC при длине32769 равен7D25,',
                'при65534 —9933, при65535 —32FA; исходный вариант во всех трёх случаях даётFFFF.',
                'Это граничные примеры, а не исчерпывающий перебор всех длин и содержимого.']
    memory_path=ROOT/'reports/memory-copy-tests.json'
    if memory_path.exists():
        memory=read('memory-copy-tests.json');counts=read('memory-count-tests.json')
        runtime_sha=hashlib.sha256((ROOT/'compat/runtime/MikroCompat.pas').read_bytes()).hexdigest()
        assert memory['runtimeSha256']==counts['runtimeSha256']==runtime_sha,'Memory-copy verification is stale'
        assert memory['nativeOracleSha256']==hashlib.sha256((ROOT/'reports/memory-copy-oracle.json').read_bytes()).hexdigest(),'Memory-copy native oracle changed'
        lines+=['','## memcpy и настоящая проверка конечности Real','',
                'Совместимый memcpy — процедура без результата, со счётчиком Word и копированием',
                'по одному байту вперёд. Сохраняются сужение DWord до16 бит и поведение пересечений:',
                'это не замена на memmove. Например, динамическая длина65536 превращается в0,',
                '65537 —в1. Такая семантика подтверждена mikroPascal, а не перенесена из C.',
                '128 сочетаний выравниваний/длин, пересечения и сужение счётчика совпали6×D/R.',
                'Попытка использовать возвращаемое значение отклоняется обоими компиляторами.',
                'Большие отдельные тесты считают каждое чтение/запись: ширина1 байт, ровно',
                'эффективная длина. Источник и охранные области назначения не меняются.',
                'Нулевая эффективная длина проверена с двумя null-указателями.',
                'Отдельное измерение инструкций memcpy приведено ниже.','',
                'ControllerFinite извлечён из RoketPas/uControllerMath побайтово без изменения',
                'тела. На20 наборах битов Real совпали обычные числа, ±0, ±Infinity, NaN,',
                'субнормальные и граничные конечные значения. Это не проверка всего математического',
                'модуля: atan2, sin/cos и аппаратная производительность FPU здесь не охвачены.',
                'Размер ниже включает всю ControllerFiniteProbe. Native использует базовые флаги.','',
                '| CPU | Mikro Flash / RAM | ARM Release Flash / RAM | Наибольшая проверенная длина memcpy |',
                '|---|---:|---:|---:|']
        for name,row in memory['targets'].items():
            p=row['ControllerFiniteProbe'];a=p['profiles']['release']
            maximum=max(c['effectiveCount'] for c in counts['targets'][name]['release']['cases'] if c['status']=='passed')
            lines.append(f"| {name} | {p['nativeFlashBytes']} / {p['nativeStaticRamBytes']} | {a['flashBytes']} / {a['staticRamBytes']} | {maximum} |")
        lines+=['','Максимумы ограничены доступной RAM для двух непересекающихся тестовых буферов.',
                'Вызов по-прежнему требует действительных указателей и достаточной памяти;',
                'это проверка работы с RAM, не проверка периферийных регистров или DMA.']
    memory_speed_path=ROOT/'reports/memory-speed.json'
    if memory_speed_path.exists():
        speed=read('memory-speed.json')
        assert speed['runtimeSha256']==hashlib.sha256((ROOT/'compat/runtime/MikroCompat.pas').read_bytes()).hexdigest(),'Memory speed comparison is stale'
        assert speed['probeSha256']==hashlib.sha256((ROOT/'tests/fixtures/MemoryCountProbe.mpas').read_bytes()).hexdigest(),'Memory speed probe changed'
        lines+=['','## Инструкции копирования памяти','',
                '112 вызовов на CPU/профиль: 4 смещения источника ×4 назначения ×длины',
                '0,1,7,16,64,256,1024. Всего21888 скопированных байтов. Измеряется BenchCopy',
                'от входа до возврата, включая загрузку глобальных указателей/длины и memcpy;',
                'startup, вызывающий BL и запись результатов исключены. Это не время и не такты.',
                'Источник, всё назначение и охранные области сверены при каждом исполнении;',
                'ровно по одному байтовому чтению и записи на элемент, null при длине0.',
                'Сравниваются baseline и O5+SSA, без утверждения о лучших возможных флагах.','',
                '| CPU | Mikro baseline / O5+SSA, инструкций | ARM Debug / Release | Release к baseline | Стек baseline / O5 / Debug / Release |',
                '|---|---:|---:|---:|---:|']
        for name,row in speed['targets'].items():
            m,o,d,a=[row[k]['totals'] for k in ['native','native-o5-ssa','debug','release']]
            lines.append(f"| {name} | {m['instructions']} / {o['instructions']} | {d['instructions']} / {a['instructions']} | {delta(m['instructions'],a['instructions'])} | {m['observedStackBytes']} / {o['observedStackBytes']} / {d['observedStackBytes']} / {a['observedStackBytes']} |")
        lines+=['','| CPU | Flash/RAM baseline | Flash/RAM O5+SSA | Flash/RAM Release | Чтения/записи baseline → Release |',
                '|---|---:|---:|---:|---:|']
        for name,row in speed['targets'].items():
            m,o,a=[row[k] for k in ['native','native-o5-ssa','release']]
            lines.append(f"| {name} | {m['flashBytes']}/{m['staticRamBytes']} | {o['flashBytes']}/{o['staticRamBytes']} | {a['flashBytes']}/{a['staticRamBytes']} | {m['totals']['dataReads']}/{m['totals']['dataWrites']} → {a['totals']['dataReads']}/{a['totals']['dataWrites']} |")
        lines+=['','Размер относится к небольшой MemoryCountProbe с startup/RTL. Два тестовых',
                'буфера размещает измеритель в настоящих областях RAM; в статическую RAM таблицы',
                'они не входят. Их размещение и резерв под стек проверяются отдельно.',
                'На M0+ FPC резервирует стек в Thumb1-функциях; большой резерв подтверждён',
                'дизассемблированием. На M4/M7 Release обходится меньшим стеком.']
    memory_variants_path=ROOT/'reports/memory-variants.json'
    if memory_variants_path.exists():
        variants=read('memory-variants.json');production=read('memory-production.json')
        baseline_bytes=subprocess.check_output(['git','show',variants['baseCommit']+':reports/memory-speed.json'],cwd=ROOT)
        assert hashlib.sha256(baseline_bytes).hexdigest()==variants['baselineSha256'],'Memory variant baseline changed'
        assert production['runtimeSha256']==variants['runtimeSha256']['wide-repeat']==hashlib.sha256((ROOT/'compat/runtime/MikroCompat.pas').read_bytes()).hexdigest(),'Memory optimization production mismatch'
        assert production['variantsSha256']==hashlib.sha256(memory_variants_path.read_bytes()).hexdigest(),'Memory optimization verification is stale'
        assert production['speedSha256']==hashlib.sha256(memory_speed_path.read_bytes()).hexdigest(),'Memory speed verification is stale'
        baseline=json.loads(baseline_bytes)
        lines+=['','## Оптимизация memcpy без изменения внешней семантики','',
                'Внешняя длина остаётся Word. Внутренний счётчик расширен до LongWord:',
                'это убирает лишнее сужение при каждом декременте. Нулевая длина выходит',
                'до цикла repeat, а положительная выполняет ровно Count байтовых копирований.',
                'Проверены два варианта в отдельных копиях RTL; выбран wide-repeat.',
                'Длины вплоть до65535 проверены там, где помещаются два буфера, пересечения',
                'и сужение DWord сохранены. Рабочие прошивки побайтово совпадают с проверенным',
                'вариантом на шести CPU в Debug/Release. Результат — меньше инструкций;',
                'аппаратное ускорение пока не измерено.','',
                '| CPU | Release инструкций до → после | Изменение | Flash до → после | Стек Release до → после |',
                '|---|---:|---:|---:|---:|']
        for name,row in variants['targets'].items():
            old=baseline['targets'][name]['release'];new=row['wide-repeat']['release']
            lines.append(f"| {name} | {old['totals']['instructions']} → {new['totals']['instructions']} | {delta(old['totals']['instructions'],new['totals']['instructions'])} | {old['flashBytes']} → {new['flashBytes']} | {old['totals']['observedStackBytes']} → {new['totals']['observedStackBytes']} |")
        lines+=['','Компромисс Debug: на M4/M7 стек вырос124→128 байт, а чтение/запись',
                '32-битного временного счётчика увеличивает байтовый трафик. На M0+ стек',
                'остался96 байт; резерв Thumb1-компилятора этим изменением не устранён.',
                'На M0+ Release вырос на12 байт Flash, на M4/M7 уменьшился на4 байта.',
                'Вариант wide-while также проверен: он немного компактнее на M0+, но требует',
                'больше инструкций Release на M4/M7. Данные до изменения закреплены в Git',
                'коммите `'+variants['baseCommit']+'`, файле reports/memory-speed.json.']
    if (ROOT/'reports/record-layout-tests.json').exists():
        layout=read('record-layout-tests.json');variant=read('variant-string-tests.json')
        guard=read('packed-alignment-investigation.json')
        for name,digest in variant['adapterHashes'].items():
            assert digest==hashlib.sha256((ROOT/'compat'/name).read_bytes()).hexdigest(),'Record adapter verification is stale: '+name
        assert guard['guardSha256']==hashlib.sha256((ROOT/'compat/packed.py').read_bytes()).hexdigest(),'Packed alignment guard changed'
        lines+=['','## Record: обычное выравнивание, packed и case','',
                'Обычные записи: 8 размеров/смещений совпадают с нативным микроPascal на шести CPU.',
                'Выравнивание полей 1/2/4, включая максимум4 для UInt64/Extended.',
                'Packed и record case — расширения: установленный mikroPascal отвергает оба синтаксиса.',
                'Проверены35 наблюдений раскладки и39 строковых/Char/вложенных вариантов на каждом',
                'CPU в Debug/Release, включая фактические байты наложенных полей.',
                'Во всех поддержанных пробах невыровненных машинных RAM-доступов:0.',
                'Прямой VAR-вызов с многобайтным packed-полем теряет сведения о выравнивании:',
                'опасный ARMv6-M store воспроизведён; рабочий адаптер отклоняет его MP020.',
                'Сравнения скорости обычных и packed-полей пока нет. Размеры ниже — целые пробы.','',
                '| CPU | Раскладка: Release Flash/RAM | Строковые варианты: Release Flash/RAM |',
                '|---|---:|---:|']
        for name,row in layout['targets'].items():
            a=row['profiles']['release'];b=variant['targets'][name]['profiles']['release']
            lines.append(f"| {name} | {a['flashBytes']}/{a['staticRamBytes']} | {b['flashBytes']}/{b['staticRamBytes']} |")
        lines+=['','Примеры и границы поддержки: [RECORD_LAYOUT.md](../docs/RECORD_LAYOUT.md).',
                'Данные: [раскладка](record-layout-tests.json), [строковые варианты](variant-string-tests.json),',
                '[исследование VAR-выравнивания](packed-alignment-investigation.json).']
    if (ROOT/'reports/operator-tests.json').exists():
        operators=read('operator-tests.json')
        assert operators['scriptSha256']==hashlib.sha256((ROOT/'tests/run_operators.py').read_bytes()).hexdigest(),'Operator test changed'
        assert operators['observerSha256']==hashlib.sha256((ROOT/'tests/run_record_layout.py').read_bytes()).hexdigest(),'Operator observer changed'
        assert operators['parameterParserSha256']==hashlib.sha256((ROOT/'compat/records.py').read_bytes()).hexdigest(),'Operator parameter parser changed'
        for name,digest in operators['inputHashes'].items():
            assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(),'Operator input verification is stale: '+name
        lines+=['','## Перегруженные операторы числовых записей','',
                'ArmMath добавляет TComplex, TQuaternion(W,X,Y,Z), TMatrix3(строка,столбец):',
                '+, бинарный/унарный -, произведение и масштабирование Real с обеих сторон.',
                'Это штатные глобальные операторы FPC, Real32/soft-float, без новых правил приоритета.',
                '735 точных числовых результатов и6 результатов примера на каждом CPU/профиле:',
                'независимые математические эталоны, скобки/приоритет, самоприсваивание, сохранность',
                'операндов. Знак нуля не сравнивается; NaN/Inf/denormal отдельно не проверены.',
                'Во всех прогонах0 невыровненных доступов и0 наблюдавшихся вызовов аллокатора.',
                'Цифры ниже относятся к полным программам, не к одной математической операции.','',
                '| CPU | Пример Release Flash/RAM | Стек примера | Проба Release Flash/RAM | Стек пробы |',
                '|---|---:|---:|---:|---:|']
        for name,row in operators['targets'].items():
            a=row['profiles']['release'];b=a['demo']
            lines.append(f"| {name} | {b['flashBytes']}/{b['staticRamBytes']} | {b['execution']['observedStackBytes']} | {a['flashBytes']}/{a['staticRamBytes']} | {a['execution']['observedStackBytes']} |")
        lines+=['','На G030 после статических данных и наблюдавшегося стека полной пробы остаётся',
                '1056 байт RAM. Большой стек включает временные записи длинного тестового main.',
                'Операторы не сравнивались по времени с mikroPascal; аппаратное FPU не включено.',
                'Примеры: [OPERATORS.md](../docs/OPERATORS.md). Данные: [operator-tests.json](operator-tests.json).']
    if (ROOT/'reports/usb-queue-tests.json').exists():
        queue = read('usb-queue-tests.json')
        for name, digest in queue['sourceHashes'].items():
            assert digest == hashlib.sha256((ROOT/name).read_bytes()).hexdigest(), 'USB queue report is stale: '+name
        lines += ['', '## Приёмная очередь USB из ServoEEPROM', '',
                  'Три неизменённых тела процедур, 92 операции и3470 побайтных/state наблюдений',
                  'на каждую сборку: совпали независимая модель, mikroPascal и ARM Pascal',
                  'Debug/Release на всех6CPU. Проверены пустота, заполнение127из128 ячеек,',
                  'отбрасывание новых байтов при переполнении, оборачивание индексов,',
                  'все256 значения и ограничение длины пакета64 байт.',
                  'Gen_Read и USB_Polling_Proc — модели. Полный драйвер остаётся отклонён',
                  'MP018(callbacks); аппаратная работа USB и IRQ не проверялась.', '',
                  'Размеры полной пробы EmptyClampFull, включая startup, модели и массив результатов:', '',
                  '| CPU | Native Flash/RAM | Native стек | Release Flash/RAM | Release стек |',
                  '|---|---:|---:|---:|---:|']
        for name, datasets in queue['targets'].items():
            row = datasets['EmptyClampFull']; release = row['profiles']['release']
            lines.append(f"| {name} | {row['nativeFlashBytes']}/{row['nativeStaticRamBytes']} | {row['nativeExecution']['observedStackBytes']} | {release['flashBytes']}/{release['staticRamBytes']} | {release['execution']['observedStackBytes']} |")
        lines += ['', 'Это не размеры полного драйвера. Инструкции вJSON включаютstartup;',
                  'время на аппаратуре и скорость отдельных процедур не измерялись.',
                  'Методика: [USB_QUEUE.md](../docs/USB_QUEUE.md). Данные: [usb-queue-tests.json](usb-queue-tests.json).']
    if (ROOT/'reports/callback-abi-investigation.json').exists():
        callbacks = read('callback-abi-investigation.json')
        for path, key in [('tests/investigate_callback_abi.py','scriptSha256'),
                          ('tests/fixtures/CallbackABI.mpas','sourceSha256')]:
            assert callbacks[key] == hashlib.sha256((ROOT/path).read_bytes()).hexdigest(), 'Callback investigation is stale: '+path
        lines += ['', '## Исследование callback ABI', '',
                  'Для трёх USB-подобных сигнатур совпали размер указателя4байта, таблица44байта',
                  'и16наблюдений адресов/смещений/вызовов на каждойиз18сборок.',
                  '13824 прямых машинных входа подтвердили различие передачи аргументов:',
                  'mikroPascal использует стек [SP]/[SP+4], FPC — R0/R1. Результат Byte',
                  'возвращается через R0; R4–R11 и SP сохранены в этих трёх функциях.',
                  'Размеров типов недостаточно для бинарной совместимости. Для взаимодействия',
                  'этих соглашений нужен отдельный переходник. Этот тест FPC использует',
                  'явно портированную программу; автоматическая поддержка проверяется отдельно.',
                  'Закрытые библиотеки и аппаратная работа USB не проверены.',
                  'Методика: [CALLBACK_ABI.md](../docs/CALLBACK_ABI.md).',
                  'Данные: [callback-abi-investigation.json](callback-abi-investigation.json).']
    if (ROOT/'reports/callback-source-tests.json').exists():
        callbacks = read('callback-source-tests.json')
        for name, digest in callbacks['sourceHashes'].items():
            assert digest == hashlib.sha256((ROOT/name).read_bytes()).hexdigest(), 'Source callbacks report is stale: '+name
        lines += ['', '## Автоматические callback внутри одного program-модуля', '',
                  'Для трёх проверенных Byte-сигнатур адаптер переводит native ^TFunction',
                  'в процедурную переменную FPC и callback^(...) в обычный вызов.',
                  '24 ARM Pascal сборки:348наблюдений и18432 машинных входа. Все6CPU,',
                  'Debug/Release, включая функции без прямых вызовов. 12 native-сборок',
                  'дали174совпадающих наблюдения. Нативная ошибка удаления функции',
                  'в этой конкретной пробе не воспроизведена.',
                  'Неверная сигнатура и несовместимый адрес функции отклоняются.',
                  'Экспорт/импорт unit проверен отдельной пробой ниже. Иные сигнатуры',
                  'и внешний ABI остаются ограничены; полный USB-драйвер ещё не переносится.',
                  'Методика: [SOURCE_CALLBACKS.md](../docs/SOURCE_CALLBACKS.md).',
                  'Данные: [callback-source-tests.json](callback-source-tests.json).']
    if (ROOT/'reports/callback-unit-tests.json').exists():
        callbacks = read('callback-unit-tests.json')
        assert callbacks['status'] == 'passed'
        for name, digest in callbacks['sourceHashes'].items():
            assert digest == hashlib.sha256((ROOT/name).read_bytes()).hexdigest(), 'Callback units report is stale: '+name
        lines += ['', '## Callback между исходными unit', '',
                  'Прямой uses, экспорт типов/таблицы/переменной и внутреннее хранилище.',
                  '24 FPC-сборки: 408 наблюдений; 9216 машинных входов в функции.',
                  '6 native-сборок: 102 совпадающих значения. Все шесть CPU, Debug/Release.',
                  'implementation uses проверен отдельно как расширение: native G030',
                  'отклоняет такой синтаксис. Закрытые/транзитивные типы, неоднозначные',
                  'имена и затенение отклоняются. Внешний бинарный ABI не поддержан.', '',
                  '| CPU | Native Flash/RAM | ARM Pascal Release Flash/RAM |',
                  '|---|---:|---:|']
        for name, row in callbacks['targets'].items():
            n=row['native']; f=row['profiles']['release']
            lines.append(f"| {name} | {n['flashBytes']} / {n['staticRamBytes']} | {f['flashBytes']} / {f['staticRamBytes']} |")
        lines += ['', 'Размеры включают startup и тестовую обвязку; аппаратное время не измерялось.',
                  'Данные: [callback-unit-tests.json](callback-unit-tests.json).']
    if (ROOT/'reports/with-investigation.json').exists():
        scoped = read('with-investigation.json')
        assert scoped['status'] == 'passed'
        for name, digest in scoped['sourceHashes'].items():
            assert digest == hashlib.sha256((ROOT/name).read_bytes()).hexdigest(), 'WITH investigation is stale: '+name
        lines += ['', '## Различие WITH при изменении указателя', '',
                  'mikroPascal следует за изменённым Ptr внутри with Ptr^, FPC сохраняет',
                  'исходную запись. MP021 теперь явно отклоняет такую цель WITH.',
                  '6 native-сборок/120 наблюдений; 12 исследовательских FPC-сборок/240',
                  'наблюдений воспроизводят различие; 12 явных портов/240 наблюдений',
                  'совпадают с native. Все шесть CPU, Debug/Release, без аппаратных тестов.',
                  'Обход защиты используется только в отдельном исследовательском процессе.',
                  'Индекс массива в WITH вычисляется один раз у обоих компиляторов в пробе.',
                  'Общий WITH со строковыми записями пока ограничен MP016.',
                  'Методика: [WITH_SEMANTICS.md](../docs/WITH_SEMANTICS.md).',
                  'Данные: [with-investigation.json](with-investigation.json).']
    if (ROOT/'reports/local-lifetime-tests.json').exists():
        lifetimes=read('local-lifetime-tests.json')
        assert lifetimes['scriptSha256']==hashlib.sha256((ROOT/'tests/run_local_lifetimes.py').read_bytes()).hexdigest(), 'Local lifetime test is stale'
        assert lifetimes['fpcSha256']==hashlib.sha256((ROOT/'fpc-arm/source/compiler/ppcrossarm.exe').read_bytes()).hexdigest(), 'Local lifetime compiler is stale'
        lines += ['', '## Сохранность локальных значений в длинной функции', '',
                  'Собственная функция из 691 строки: 36 real, запись, массив, вызовы,',
                  'ветвления, повторные входы и одноимённые глобальные переменные.',
                  'Проверены program и unit: 48 native-сборок и 24 FPC-сборки,',
                  '34 200 совпадающих значений. Старый сбой uTrack не воспроизведён.',
                  'Следующая таблица относится только к варианту пробы внутри unit.', '',
                  '| CPU | Native O5+SSA Flash/RAM/стек | ARM Pascal Release Flash/RAM/стек |',
                  '|---|---:|---:|']
        for name,row in lifetimes['targets'].items():
            n=row['unit']['native']['O5-SSA'];f=row['unit']['profiles']['release']
            lines.append(f"| {name} | {n['flashBytes']} / {n['staticRamBytes']} / {n['execution']['observedStackBytes']} | {f['flashBytes']} / {f['staticRamBytes']} / {f['execution']['observedStackBytes']} |")
        lines += ['', 'Все размеры — байты, стек — наблюдаемый максимум на проверенных входах.',
                  'Включены startup и контрольная обвязка, это не размеры полного uTrack.',
                  'Число инструкций в JSON включает сбор результатов и не является временем на плате.',
                  'Исходный алгоритм TrackFind пока не исполнялся; обнаружено состояние',
                  'между вызовами, которое нельзя автоматически переносить в локальные.',
                  'Методика: [LOCAL_LIFETIMES.md](../docs/LOCAL_LIFETIMES.md).',
                  'Данные: [local-lifetime-tests.json](local-lifetime-tests.json).']
    if (ROOT/'reports/string-constant-tests.json').exists():
        constants=read('string-constant-tests.json')
        for name,digest in constants['sourceHashes'].items():
            assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(), 'String constants report is stale: '+name
        lines += ['', '## Строковые константы Dev1585 / F401', '',
                  'Шесть неизменённых объявлений cInit и шесть граничных примеров:',
                  'пустые/полные строки, нулевой остаток, ASCII-коды и 255 байт содержимого.',
                  '12 native + 24 FPC-сборки:20304 совпадения и432 проверки размещения во Flash.',
                  'Тесты program и unit на шести CPU. Полный Dev1585 этим не собран.', '',
                  '| CPU | Native Flash/RAM | ARM Pascal Release Flash/RAM |',
                  '|---|---:|---:|']
        for name,row in constants['targets'].items():
            n=row['program']['native'];f=row['program']['profiles']['release']
            lines.append(f"| {name} | {n['flashBytes']} / {n['staticRamBytes']} | {f['flashBytes']} / {f['staticRamBytes']} |")
        lines += ['', 'Размеры в байтах включают startup и обвязку program-пробы.',
                  'Первая диагностика настоящего Dev1585 переместилась со строки6 на378:',
                  'дальше требуется поддержка импортированной строки StrRegRab.',
                  'Данные: [string-constant-tests.json](string-constant-tests.json).',
                  'Методика: [STRING_CONSTANTS.md](../docs/STRING_CONSTANTS.md).']
    if (ROOT/'reports/string-import-tests.json').exists():
        imported=read('string-import-tests.json')
        for name,digest in imported['sourceHashes'].items():
            assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(), 'String import report is stale: '+name
        lines += ['', '## Строки между модулями: StrRegRab', '',
                  'Прямой uses для string[N], Char-буфера и read-only константы.',
                  '6 native-сборок/234 наблюдения;24 FPC-сборки/936 наблюдений.',
                  'Проверены Debug/Release, три unit и расширение implementation uses.',
                  'Неверный косвенный импорт отклонён с удалением старого маркера сборки.', '',
                  '| CPU | Native Flash/RAM | ARM Pascal Release Flash/RAM |',
                  '|---|---:|---:|']
        for name,row in imported['targets'].items():
            n=row['native'];f=row['profiles']['release']
            lines.append(f"| {name} | {n['flashBytes']} / {n['staticRamBytes']} | {f['flashBytes']} / {f['staticRamBytes']} |")
        lines += ['', 'Размеры в байтах включают startup и тестовую обвязку, не полный Dev1585.',
                  'На этапе импортов Dev1585 останавливался на строке479: Char-элемент',
                  'UART-буфера передавался процедуре с Byte-параметром; этот этап закрыт ниже.',
                  'Данные: [string-import-tests.json](string-import-tests.json).',
                  'Методика: [STRING_IMPORTS.md](../docs/STRING_IMPORTS.md).']
    if (ROOT/'reports/char-call-tests.json').exists():
        calls=read('char-call-tests.json')
        assert calls['status']=='passed'
        for name,digest in calls['sourceHashes'].items():
            assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(), 'Char call report is stale: '+name
        lines += ['', '## Char-буфер в Byte-параметре процедуры', '',
                  'Все256 значений:12 native и24 FPC Debug/Release сборки на6CPU,',
                  '27 648 совпавших результатов. Program и unit с импортированным буфером.',
                  'F401RC program Flash/RAM: mikroPascal784/3088, Release897/3196;',
                  'unit:896/6166 и977/6288. Это тестовые программы, не полный F401.',
                  'В Dev1585 снят отказ479; следующий проход обнаружил MP001на28:',
                  'символы в константных Byte-массивах; этот барьер закрыт следующим этапом.',
                  'Данные: [char-call-tests.json](char-call-tests.json).',
                  'Границы: [CHAR_ARGUMENTS.md](../docs/CHAR_ARGUMENTS.md).']
    if (ROOT/'reports/byte-constant-tests.json').exists():
        packets=read('byte-constant-tests.json')
        assert packets['status']=='passed'
        for name,digest in packets['sourceHashes'].items():
            assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(), 'Byte constant report is stale: '+name
        lines += ['', '## Символы в константных Byte-массивах', '',
                  '17 неизменённых объявлений cFUN из Dev1585; все256 коды и94 ASCII-символа.',
                  '12 native +24 FPC D/R сборки,27 612 совпадений и684 проверки Flash.',
                  'F401RC program Flash/RAM: mikroPascal4304/3156, Release3485/3256;',
                  'unit4416/6306 и4917/6420. Это пробы, не полное приложение.',
                  'Многоcимвольный literal удаляет старый маркер сборки; запись const отвергнута.',
                  'На этом этапе Dev1585:Single=Real на59; uHX711:LongIntToHex на175 (закрыт ниже).',
                  'Данные: [byte-constant-tests.json](byte-constant-tests.json).',
                  'Границы: [BYTE_CONSTANTS.md](../docs/BYTE_CONSTANTS.md).']
    if (ROOT/'reports/signed-hex-tests.json').exists():
        signed=read('signed-hex-tests.json')
        assert signed['status']=='passed'
        for name,digest in signed['sourceHashes'].items():
            assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(), 'Signed HEX report is stale: '+name
        lines += ['', '## LongIntToHex: знаковое HEX-форматирование', '',
                  '38 входов, три буфера,6 native+12 ARM D/R сборок:21 204 совпавших байта.',
                  'MinLongInt даёт80000000, -1 даётFFFFFFFF. Проверены NUL и остаток буфера.',
                  'Короткий var string останавливается до первой записи в Debug/Release.',
                  'F401RC Flash/RAM: mikroPascal1360/4757, Release1605/4880.',
                  'Счётчики ниже включают startup и тестовые циклы; это не чистое ядро',
                  'форматирования, не такты и не измеренное аппаратное время.', '',
                  '| CPU | Native инструкции | Release инструкции | Native стек | Release стек |',
                  '|---|---:|---:|---:|---:|']
        for name,row in signed['targets'].items():
            n=row['native']['execution'];r=row['release']['execution']
            lines.append(f"| {name} | {n['executedInstructions']} | {r['executedInstructions']} | {n.get('observedStackBytes','—')} | {r.get('observedStackBytes','—')} |")
        lines += ['', 'uHX711 проходит пять HEX-вызовов; последующий отказ FloatToStr снят отдельным этапом ниже.',
                  'Полного F401 ещё нет. Данные: [signed-hex-tests.json](signed-hex-tests.json).',
                  'Методика: [SIGNED_HEX.md](../docs/SIGNED_HEX.md).']
    if (ROOT/'reports/scoped-alias-tests.json').exists():
        aliases=read('scoped-alias-tests.json')
        for name,digest in aliases['sourceHashes'].items():
            assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(), 'Scoped alias report is stale: '+name
        lines += ['', '## Явные псевдонимы типов из Dev1585', '',
                  'Single = Real и SmallInt = integer: 4/2 байта; tRecBuf — 72 байта.',
                  '54 сборки (program, публичный и приватный unit на шести CPU), 8 802 совпадения.',
                  'Проверены 35 смещений/размеров полей, все байты записи и вычисления/VAR-вызовы.',
                  'Поля b0…b17 теперь записываются напрямую; запрет скалярного .bN сохранён.',
                  'Ниже размеры целых тестовых образов со startup и сбором результатов.', '',
                  '| CPU / форма | Native Flash | Release Flash | Native RAM | Release RAM |',
                  '|---|---:|---:|---:|---:|']
        for name,forms in aliases['targets'].items():
            for form,row in forms.items():
                n=row['native'];r=row['release']
                lines.append(f"| {name} / {form} | {n['flashBytes']} | {r['flashBytes']} | {n['staticRamBytes']} | {r['staticRamBytes']} |")
        lines += ['', 'Обе версии Dev1585 теперь преобразуются; полного F401 пока нет.',
                  'Данные: [scoped-alias-tests.json](scoped-alias-tests.json).',
                  'Области видимости и ограничения: [SCOPED_ALIASES.md](../docs/SCOPED_ALIASES.md).']
    if (ROOT/'reports/record-member-tests.json').exists():
        packets=read('record-member-tests.json')
        for name,digest in packets['sourceHashes'].items():
            assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(), 'Record member report is stale: '+name
        lines += ['', '## Настоящий пакет Dev1585: RecBufToBuffer и CalCRC', '',
                  'Исполняемые токены обеих процедур сохранены. UART заменён моделью захвата;',
                  'датчики представлены тестовыми переменными исходных типов.',
                  '36 сборок, 42 660 совпадений: 64-байтовый пакет с XOR, буфер/хвост, запись и счётчики.',
                  'Числа ниже включают startup и тестовую обвязку; это не аппаратное время.', '',
                  '| CPU / форма | Native Flash | Release Flash | Native RAM | Release RAM | Native / Release инструкции |',
                  '|---|---:|---:|---:|---:|---:|']
        for name,forms in packets['targets'].items():
            for form,row in forms.items():
                n=row['native'];r=row['release']
                lines.append(f"| {name} / {form} | {n['flashBytes']} | {r['flashBytes']} | {n['staticRamBytes']} | {r['staticRamBytes']} | {n['execution']['executedInstructions']} / {r['execution']['executedInstructions']} |")
        lines += ['', 'Обычные поля bN распознаны по типу записи; биты регистров остаются неподдержанными.',
                  'Frontend принимает 76/231 модулей, GozStend — 5/12; это не сборка всего F401.',
                  'Данные: [record-member-tests.json](record-member-tests.json).',
                  'Методика: [RECORD_MEMBERS.md](../docs/RECORD_MEMBERS.md).']
    if (ROOT/'reports/float-format-investigation.json').exists():
        formatting=read('float-format-investigation.json')
        rounding=read('float-rounding-investigation.json')
        for report in (formatting,rounding):
            for name,digest in report['sourceHashes'].items():
                assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(), 'Float investigation is stale: '+name
        lines += ['', '## Обнаруженные ограничения FloatToStr и Real', '',
                  'Исследование завершено; проверенная реализация FloatToStr описана ниже.',
                  'На пяти M4/M7-целях прямой native-вызов с глобальным Real передаёт адрес',
                  'числа вместо строки и повреждает соседнюю переменную. Обёртка с Real-параметром',
                  'устраняет этот сбой в тесте; на G030 он не воспроизведён.',
                  '48 native сборок: 1 056 конечных входов на CPU, NaN/Inf и проверки режима.',
                  f"Независимая модель конечного диапазона совпала с {formatting['modelChecked']} результатами.",
                  'M4/M7 startup выбирает округление к нулю (FPSCR $00C00000). FPC SOFT',
                  'использует ближайшее; 18 сборок обычного умножения подтвердили различие',
                  'на один младший бит. Побитная совместимость произвольной Real-арифметики',
                  'пока не достигнута. Это не опровергает совпадение ранее проверенных входов.',
                  'Подробности: [FLOAT_COMPATIBILITY.md](../docs/FLOAT_COMPATIBILITY.md).',
                  'Данные: [форматирование](float-format-investigation.json),',
                  '[арифметика](float-rounding-investigation.json).']
    if (ROOT/'reports/float-format-tests.json').exists():
        formatting=read('float-format-tests.json')
        assert formatting['oracleSha256']==hashlib.sha256((ROOT/'reports/float-format-investigation.json').read_bytes()).hexdigest()
        for name,digest in formatting['sourceHashes'].items():
            assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(), 'Float formatter test is stale: '+name
        observations=sum(row['execution']['observations'] for target in formatting['targets'].values() for row in target.values())
        lines += ['', '## Проверенный FloatToStr', '',
                  'Конечные Real с abs(x)<2^31; фиксированные пять дробных цифр с целевой семантикой округления.',
                  '776 входов на CPU, Debug/Release, три формы вызова: 27 936 совпавших строковых результатов.',
                  str(observations)+' наблюдений байтов, исходных битов и защитных слов. Хвост после NUL не меняется.',
                  'Точный буфер string[7] с защитными словами проверен в 12 сборках. NaN/Inf, выход за диапазон',
                  'и короткий открытый буфер в G030 D/R останавливаются до любой записи. MP016 удаляет stale build marker.',
                  '', '| CPU | Debug Flash / RAM | Release Flash / RAM | Release инструкции | Release стек |',
                  '|---|---:|---:|---:|---:|']
        for name,row in formatting['targets'].items():
            debug=row['debug'];release=row['release'];stats=release['execution']
            lines += [f"| {name} | {debug['flashBytes']} / {debug['staticRamBytes']} | {release['flashBytes']} / {release['staticRamBytes']} | {stats['instructions']} | {stats['observedStackBytes']} |"]
        lines += ['', 'Размеры и инструкции относятся ко всему тесту, включая startup и сбор результатов.',
                  'Нативный oracle имеет другой тестовый код; это не прямое сравнение скорости форматтера.',
                  'uHX711 теперь упирается в sbit:10; frontend остаётся76/231, полный F401 ещё не собран.',
                  'Данные: [float-format-tests.json](float-format-tests.json).']
    if (ROOT/'reports/soft-rounding-control.json').exists():
        control=read('soft-rounding-control.json')
        assert control['oracleSha256']==hashlib.sha256((ROOT/'reports/float-rounding-investigation.json').read_bytes()).hexdigest()
        for name,digest in control['sourceHashes'].items():
            assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(), 'SOFT rounding control is stale: '+name
        lines += ['', '## Управление округлением FPC SOFT', '',
                  '12 ARM-сборок, 252 наблюдения: nearest, явный truncate и восстановление nearest.',
                  'Шесть произведений при целевом режиме совпадают с native. Глобальный startup не менялся.',
                  'Нужны проверки остальных операций и преобразований; общая Real-совместимость остаётся открытой.',
                  'Данные: [soft-rounding-control.json](soft-rounding-control.json).']
    if (ROOT/'reports/bit-investigation.json').exists():
        bits=read('bit-investigation.json')
        for name,digest in bits['sourceHashes'].items():
            assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(), 'Bit investigation is stale: '+name
        assert bits['fpcSha256']==hashlib.sha256((ROOT/'fpc-arm/source/compiler/ppcrossarm.exe').read_bytes()).hexdigest(), 'Bit investigation compiler is stale'
        lines += ['', '## sbit и обращения к регистрам: исследование перед автоматическим переносом', '',
                  '36 образов: native default/O5+SSA, явный FPC-порт Debug/Release, контроль NOT Byte.',
                  '1 620 наблюдений значений и 2 934 событий MMIO проверены, включая ожидаемый дефект G030.',
                  'Native и исправленный явный порт: 1 080 совпадений значений, 1 956 событий MMIO.',
                  'Сравниваются порядок, адрес, ширина и значение каждого обращения; вход изменяется при чтении.',
                  'F401 использует bit-band; G030/M7 — чтение и запись регистра. В Unicorn bit-band явно моделируется только для M4.',
                  'Присваивание биту использует младший бит числа. NOT бита и NOT Byte различаются.',
                  '', '| CPU | Native default Flash/RAM | Явный порт Release Flash/RAM | Native / порт: инструкции | Native / порт: стек |',
                  '|---|---:|---:|---:|---:|']
        for name,row in bits['targets'].items():
            n=row['default'];f=row['explicitPort']['release']
            lines += [f"| {name} | {n['flashBytes']} / {n['staticRamBytes']} | {f['flashBytes']} / {f['staticRamBytes']} | {n['execution']['instructions']} / {f['execution']['instructions']} | {n['execution']['observedStackBytes']} / {f['execution']['observedStackBytes']} |"]
        lines += ['', 'Включены startup и наблюдение результатов; в FPC фазовые метки пишутся через Write32.',
                  'Это не чистое измерение скорости битовых операций, не такты и не проверка платы.',
                  'На G030 обнаружено NOT Byte -> DWord: FPC даёт $FFFFFFFF вместо 255 при нулевом входе.',
                  'Контроль воспроизведён в D/R; на M4/M7 данная проба совпадает. Явная маска исправляет исследовательский порт.',
                  'На этапе исследования FPC/адаптер не менялись; последующее включение sbit описано ниже.',
                  'Матрица остаётся76/231; полный F401 не собран.',
                  'Подробности и первичные источники: [BIT_ACCESS.md](../docs/BIT_ACCESS.md).',
                  'Данные: [bit-investigation.json](bit-investigation.json).']
    if (ROOT/'reports/gpio-layer-tests.json').exists():
        gpio=read('gpio-layer-tests.json')
        for name,digest in gpio['sourceHashes'].items():
            assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(), 'GPIO layer report is stale: '+name
        assert gpio['fpcSha256']==hashlib.sha256((ROOT/'fpc-arm/source/compiler/ppcrossarm.exe').read_bytes()).hexdigest(), 'GPIO compiler is stale'
        assert gpio['baselineSha256']==hashlib.sha256((ROOT/'reports/bit-investigation.json').read_bytes()).hexdigest(), 'GPIO native baseline is stale'
        lines += ['', '## Проверенный генератор доступа к GPIO A/B', '',
                  '120 ARM-образов: 24 полные пробы, 24 проверки крайних битов, 72 ожидаемых останова до GPIO.',
                  '12 дополнительных сборок с чужим CPU отклонены; общий набор адаптера — 153 теста.',
                  'Порт A совпал с native-эталоном по значениям и порядку MMIO; порт B проверен независимой моделью.',
                  'F401 использует bit-band; G030/M7 — 32-битное чтение/маскирование/запись.',
                  'Генератор проверяет адрес, номер бита и направление; IDR разрешено только читать.',
                  'Это предшествующий этап GPIO; автоматический перевод подключён следующим этапом ниже.', '',
                  '| CPU | Debug Flash/RAM | Release Flash/RAM | Release инструкции | Release стек |',
                  '|---|---:|---:|---:|---:|']
        for name,row in gpio['targets'].items():
            d=row['positive']['A-debug'];r=row['positive']['A-release']
            lines += [f"| {name} | {d['flashBytes']} / {d['staticRamBytes']} | {r['flashBytes']} / {r['staticRamBytes']} | {r['execution']['instructions']} | {r['execution']['observedStackBytes']} |"]
        lines += ['', 'Числа относятся к целой пробе порта A со startup, проверками аргументов и сбором результатов.',
                  'Это не чистая скорость операции; аппаратных проверок и проверки конкурентного доступа не было.',
                  'Контракт: [GPIO_LAYER.md](../docs/GPIO_LAYER.md). Данные: [gpio-layer-tests.json](gpio-layer-tests.json).']
    if (ROOT/'reports/sbit-binding-tests.json').exists():
        binding=read('sbit-binding-tests.json')
        for name,digest in binding['sourceHashes'].items():
            assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(), 'sbit binding report is stale: '+name
        assert binding['fpcSha256']==hashlib.sha256((ROOT/'fpc-arm/source/compiler/ppcrossarm.exe').read_bytes()).hexdigest()
        assert binding['baselineSha256']==hashlib.sha256((ROOT/'reports/bit-investigation.json').read_bytes()).hexdigest()
        assert binding['corpusMatrixSha256']==hashlib.sha256((ROOT/'reports/corpus-matrix.json').read_bytes()).hexdigest()
        lines += ['', '## Области видимости и привязка объявлений sbit', '',
                  'В копиях восьми проектов: 45 модулей-конфигураций со sbit, шесть модулей / 14 объявлений привязаны.',
                  'Включены семь алиасов uHX711 и три uADXL345Soft. Остальные 39 модулей сохраняют явные пробелы.',
                  'Это анализ деклараций, не перевод выражений и не сборка старого проекта.',
                  '12 ARM-проб helper-вызовов: 540 значений и 978 упорядоченных событий MMIO совпали с native.',
                  'Пять групп scope-тестов; общий набор 158 тестов. Аппаратных проверок нет.',
                  'Контракт и размеры: [SBIT_BINDINGS.md](../docs/SBIT_BINDINGS.md).',
                  'Данные: [sbit-binding-tests.json](sbit-binding-tests.json).']
    if (ROOT/'reports/sbit-expression-tests.json').exists():
        sbits=read('sbit-expression-tests.json')
        for name,digest in sbits['sourceHashes'].items():
            assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(), 'sbit expression report is stale: '+name
        assert sbits['fpcSha256']==hashlib.sha256((ROOT/'fpc-arm/source/compiler/ppcrossarm.exe').read_bytes()).hexdigest()
        lines += ['', '## Автоматический перевод локальных GPIO sbit', '',
                  'Теперь подключён к apc.py build с выбранным CPU. 48 сравнительных образов program/unit:',
                  'native default/O5+SSA и ARM Pascal D/R, 3 072 значения, 6 384 упорядоченных события MMIO.',
                  '24 отдельных контроля двойного NOT и NOT сравнения: native G030 падает при линковке исходных выражений,',
                  'ARM Pascal совпадает с эквивалентным чтением по значениям и трассе. Общий набор163 теста.',
                  'Ниже основная проба program: native default / ARM Pascal Release, включая startup и результаты.', '',
                  '| CPU | Native / Release Flash | Native / Release RAM | Native / Release инструкции | Native / Release стек |',
                  '|---|---:|---:|---:|---:|']
        for name,forms in sbits['targets'].items():
            n= forms['program']['native'];r=forms['program']['release']
            lines += [f"| {name} | {n['flashBytes']} / {r['flashBytes']} | {n['staticRamBytes']} / {r['staticRamBytes']} | {n['execution']['instructions']} / {r['execution']['instructions']} | {n['execution']['observedStackBytes']} / {r['execution']['observedStackBytes']} |"]
        lines += ['', 'Накладные расходы проверяемых общих GPIO-функций значительны; статические обращения требуют отдельной оптимизации.',
                  'Это инструкции эмулятора, не такты/аппаратное время. Полный F401 пока не собран.',
                  'uHX711 теперь упирается в LongInt/сдвиг/бит на строке91; frontend остаётся76/231.',
                  'Контракт: [SBIT_EXPRESSIONS.md](../docs/SBIT_EXPRESSIONS.md). Данные: [sbit-expression-tests.json](sbit-expression-tests.json).']
    if (ROOT/'reports/sbit-shift-tests.json').exists():
        shift=read('sbit-shift-tests.json')
        for name,digest in shift['sourceHashes'].items():
            assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(), 'sbit shift report is stale: '+name
        assert shift['fpcSha256']==hashlib.sha256((ROOT/'fpc-arm/source/compiler/ppcrossarm.exe').read_bytes()).hexdigest()
        lines += ['', '## Integer/LongInt: сдвиг и добавление входного бита', '',
                  'Проверенная форма self := (self shl 1) or sbit из HX711/ADXL.',
                  '24 ARM-образа, 1 056 значений, 1 008 GPIO-чтений; local/global и VAR проверены.',
                  '166 общих тестов. Frontend77/231, GozStend6/12; uADXL345Soft принят frontend, не собран целиком.',
                  'uHX711 теперь остановлен на state13.0:95. Размеры ниже — целая синтетическая проба со startup.', '',
                  '| CPU | Native / Release Flash | Native / Release RAM | Native / Release инструкции | Native / Release стек |',
                  '|---|---:|---:|---:|---:|']
        for name,row in shift['targets'].items():
            n=row['native'];r=row['release']
            lines += [f"| {name} | {n['flashBytes']} / {r['flashBytes']} | {n['staticRamBytes']} / {r['staticRamBytes']} | {n['execution']['instructions']} / {r['execution']['instructions']} | {n['execution']['observedStackBytes']} / {r['execution']['observedStackBytes']} |"]
        lines += ['', 'Это исполненные инструкции эмулятора, не такты или аппаратное время.',
                  'Контракт: [SBIT_SIGNED_SHIFT.md](../docs/SBIT_SIGNED_SHIFT.md). Данные: [sbit-shift-tests.json](sbit-shift-tests.json).']
    if (ROOT/'reports/ram-bit-tests.json').exists():
        ram=read('ram-bit-tests.json')
        for name,digest in ram['sourceHashes'].items():
            assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(), 'RAM bit report is stale: '+name
        assert ram['fpcSha256']==hashlib.sha256((ROOT/'fpc-arm/source/compiler/ppcrossarm.exe').read_bytes()).hexdigest()
        lines += ['', '## Биты переменных RAM', '',
                  'Byte/Word/DWord/Integer/LongInt уровня модуля, .N/.BN, чтение/запись и GPIO-взаимодействие.',
                  '48 сравнительных ARM-образов, 12 048 значений; SRAM bit-band F401 сохранён.',
                  '192 отрицательных исполнения и 12 отказов неподходящего CPU. Общий набор170 тестов.',
                  'На этапе RAM матрица75/231, GozStend5/12: два ранее пропущенных числовых селектора теперь явно отклоняются.',
                  'uHX711 продвинулся до Boolean-условия:126. Полная программа F401 не собрана.',
                  'Функции RAM/GPIO пока существенно дороже native; это очередной этап оптимизации.',
                  'Эта группа проверяет модульное хранение; локальные/параметры описаны в новом разделе ниже.',
                  'Подробные размеры, инструкции, ширины доступа и ограничения: [RAM_BITS.md](../docs/RAM_BITS.md).',
                  'Данные: [ram-bit-tests.json](ram-bit-tests.json).',
                  'Native VAR Integer: чтение бита15 после записи вызывает ошибку линковки G030; это отдельный дефект.',
                  'Исследование библиотек теперь опирается также на сохранённые [листинги проектов](../docs/LISTING_LIBRARY_NOTES.md).']
    if (ROOT/'reports/bit-condition-tests.json').exists():
        conditions=read('bit-condition-tests.json')
        for name,digest in conditions['sourceHashes'].items():
            assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(), 'Bit condition report is stale: '+name
        assert conditions['fpcSha256']==hashlib.sha256((ROOT/'fpc-arm/source/compiler/ppcrossarm.exe').read_bytes()).hexdigest()
        lines += ['', '## Составные условия с GPIO/RAM-битами', '',
                  'AND/OR/XOR явных сравнений: полное вычисление, порядок и число чтений GPIO.',
                  '72 ARM-образа: 60 основных program/unit (native default/O4+SSA/O5+SSA, FPC D/R) и12 NOT-контролей.',
                  '12 672 значения, 20 304 GPIO-события; результаты проверяет независимая модель.',
                  'Глобальный режим Boolean не изменён; raw Boolean-переменные и вызовы ещё не поддержаны.',
                  'Данные и размеры: [BIT_CONDITIONS.md](../docs/BIT_CONDITIONS.md), [bit-condition-tests.json](bit-condition-tests.json).']
    if (ROOT/'reports/gpio-library-tests.json').exists():
        library=read('gpio-library-tests.json')
        for name,digest in library['sourceHashes'].items():
            assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(), 'GPIO library report is stale: '+name
        assert library['fpcSha256']==hashlib.sha256((ROOT/'fpc-arm/source/compiler/ppcrossarm.exe').read_bytes()).hexdigest()
        lines += ['', '## Собственные GPIO_Digital_Input/Output для F401', '',
                  'Явно подключаемый MikroGPIOF401 для A/B/C, без бинарной зависимости от .emcl.',
                  '15 основных образов ×324 вызова, 96 отрицательных исполнений, 6 отказов другого CPU.',
                  'Native LOW/HIGH/ALL сохраняет PUPDR:162 воспроизведения в9 образах; own применяет единый контракт.',
                  'Доступен явный --library gpio-f401; автоматического импорта .mppar/.emcl ещё нет, полного F401 это не завершает.',
                  'Размеры и ограничения: [GPIO_LIBRARY.md](../docs/GPIO_LIBRARY.md), [gpio-library-tests.json](gpio-library-tests.json).']
    if (ROOT/'reports/runtime-library-tests.json').exists():
        imported=read('runtime-library-tests.json')
        for name,digest in imported['sourceHashes'].items():
            assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(), 'Runtime library import report is stale: '+name
        assert imported['fpcSha256']==hashlib.sha256((ROOT/'fpc-arm/source/compiler/ppcrossarm.exe').read_bytes()).hexdigest()
        lines += ['', '## Выбор собственных библиотек без правок legacy-исходника', '',
                  '--library gpio-f401 подключает наш unit только к сборочным копиям.',
                  '12 ARM-образов program/unit D/R:39 144 значения,3 888 GPIO-инициализаций;175 общих тестов.',
                  'Проверены конфликты имён, CPU, SHA копии, координаты и удаление старого маркера успеха.',
                  'Команда и границы: [RUNTIME_LIBRARIES.md](../docs/RUNTIME_LIBRARIES.md), [runtime-library-tests.json](runtime-library-tests.json).']
    if (ROOT/'reports/gpioc-tests.json').exists():
        port_c=read('gpioc-tests.json')
        for name,digest in port_c['sourceHashes'].items():
            assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(), 'GPIOC report is stale: '+name
        assert port_c['fpcSha256']==hashlib.sha256((ROOT/'fpc-arm/source/compiler/ppcrossarm.exe').read_bytes()).hexdigest()
        lines += ['', '## GPIOC F401: текущее расширение', '',
                  '96 ARM-образов:6 144 значения,11 328 MMIO-событий,4 032 IDR-чтения.',
                  'Проверены выходные биты0/2/13/15, program/unit, native default/O4+SSA и FPC D/R.',
                  'Генератор GPIO:132 исполнения и12 отказов CPU;176 общих тестов.',
                  'На этапе GPIOC матрица была77/231; ServoEEPROM4/8, GozStend6/12. Это не полные сборки.',
                  'На этапе GPIOC ServoEEPROM останавливался на бите параметра; последующее продвижение приведено ниже.',
                  'F401 program Release-проба выросла2577→2605 байт; другие CPU этой пробы без изменения размера.',
                  'Подробности: [GPIOC_F401.md](../docs/GPIOC_F401.md), [gpioc-tests.json](gpioc-tests.json).']
    if (ROOT/'reports/f401-vector-audit.json').exists():
        vectors=read('f401-vector-audit.json')
        for name,digest in vectors['sourceHashes'].items():
            assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(), 'Vector audit is stale: '+name
        lines += ['', '## Независимый аудит констант векторов F401', '',
                  '99 IVT-констант каждого CC/RC/RE совпали с ST;64 CMSIS IRQn сверены с startup каждого варианта.',
                  'ST-файлы закреплены ревизией и SHA. Это297 проверок legacy-констант, не исполнение обработчиков.',
                  'IVT_INT_TIM2=44, CMSIS TIM2_IRQn=28: преобразование необходимо на границе API.',
                  'Аудит сам по себе не включает iv/ics или NVIC API; production-проверки приведены ниже. [Аудит и воспроизведение](../docs/F401_VECTOR_AUDIT.md).']
    if (ROOT/'reports/ram-scope-tests.json').exists():
        scopes=read('ram-scope-tests.json','passed production controls; native defects recorded')
        chanel=read('save-chanel-tests.json','passed extracted computation; full driver not supported')
        for label,report in [('RAM scopes',scopes),('SaveChanel',chanel)]:
            assert report['status'].startswith('passed'), (label,report['status'])
            for name,digest in report['sourceHashes'].items():
                assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(), label+' report is stale: '+name
            assert report['fpcSha256']==hashlib.sha256((ROOT/'fpc-arm/source/compiler/ppcrossarm.exe').read_bytes()).hexdigest()
        cases=[b for target in scopes['targets'].values() for case in target['cases'].values() for b in case['builds'].values()]
        accepted=[b for b in cases if b['status']=='matched']
        recursive=[b for target in scopes['targets'].values() for b in target['recursive'].values()]
        count=sum(len(b['values']) for b in accepted+recursive)
        frames=sum(b['frames'] for target in chanel['targets'].values() for b in target.values())
        checked=sum(b['checkedValues'] for target in chanel['targets'].values() for b in target.values())
        lines += ['', '## Локальные RAM-биты и параметры: поддержка в адаптере', '',
                  'Лексическое разрешение имён в верхнеуровневых procedure/function, value/VAR и local; program/unit.',
                  f"{len(accepted)+len(recursive)} корректных ARM-исполнения, {count:,} значений;12 рекурсивных контролей входят в итог.",
                  '8 native G030 link failures и2 недопустимых по выравниванию native-образа не включены в успешные исполнения.',
                  'Непроверенные CONST/OUT/CONSTREF, вложенные процедуры, процедурные типы и неопределённые привязки остаются MP022.',
                  f"Неизменённая SaveChanel из ServoEEPROM:12 образов F401CC/RC/RE, {frames:,} кадров, {checked:,} значений.",
                  'Все2048 допустимых входов плюс6 отказов; проверены75 выходных слов и сохранность аргумента вызывающей стороны.',
                  '| CPU | Native default / O5+SSA / ARM Release BIN | Native / ARM Release RAM |',
                  '|---|---:|---:|']
        for name,row in chanel['targets'].items():
            a,b,c=row['native'],row['native-O5-SSA'],row['release']
            lines += [f"| {name} | {a['flashBytes']} / {b['flashBytes']} / {c['flashBytes']} | {a['staticRamBytes']} / {c['staticRamBytes']} |"]
        lines += ['', 'Это размеры вычислительной пробы со startup/обвязкой. Скорость DShot, таймер/DMA/IRQ и аппаратные тайминги не измерялись.',
                  'После последующего включения ISR матрица83/231; GozStend10/12, ServoEEPROM5/8. Полные F401 ещё не собираются: SysTick MMIO/record constants.',
                  '[RAM_SCOPES.md](../docs/RAM_SCOPES.md), [ram-scope-tests.json](ram-scope-tests.json), [save-chanel-tests.json](save-chanel-tests.json).']
        if compiler_regression is None and (ROOT/'reports/ram-scope-regression-identity.json').exists():
            identity=read('ram-scope-regression-identity.json')
            assert identity['status']=='passed'
            for name,row in identity['reports'].items():
                assert row['reportSha256']==hashlib.sha256((ROOT/'reports'/name).read_bytes()).hexdigest()
            lines += [f"После расширения {identity['identicalImages']} ранее проверенных BIN побайтово совпадают с коммитом0988edc."]
    if (ROOT/'reports/f401-isr-investigation.json').exists():
        isr=read('f401-isr-investigation.json','passed explicit ISR research; production checked separately')
        for name,digest in isr['sourceHashes'].items():
            assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(),'ISR research is stale: '+name
        assert isr['fpcSha256']==hashlib.sha256((ROOT/'fpc-arm/source/compiler/ppcrossarm.exe').read_bytes()).hexdigest()
        summary=isr['summary']
        lines += ['', '## Исследование оболочки ISR F401', '',
            f"{summary['images']} образов, {summary['contexts']} сценариев, {summary['nestedContexts']} вложений, {summary['handlerReturns']} возвратов.",
            f"{summary['independentValues']} значений совпали; четыре отрицательных контроля наблюдателя обнаруживают повреждение контекста.",
            'Исполняются настоящие ARM-тела/оболочки, но вход и снятие аппаратного кадра явно моделирует Python: Unicorn сообщает EXC_RETURN через hook8.',
            'Этот набор использует явный FPC и исследовательский startup; production-путь проверен отдельно ниже. В этом исследовательском отчёте NVIC, приоритеты, FPU и аппаратные IRQ не проверялись.',
            '| Режим, все три F401 | BIN | Статическая RAM |', '|---|---:|---:|']
        for name,row in isr['targets']['STM32F401CC']['builds'].items():
            lines += [f"| {name} | {row['flashBytes']} | {row['staticRamBytes']} |"]
        lines += ['', 'Размеры целой пробы. Текущий FPC использует внутреннее выравнивание стека4; оболочка обеспечивает8 на входе в тело, без общего обещания EABI.',
            '[Методика и ограничения](../docs/ISR_ABI_INVESTIGATION.md), [данные](f401-isr-investigation.json), спорный пунктSD21.']
    if (ROOT/'reports/hardware-f401-flash-tests.json').exists():
        hardware=read('hardware-f401-flash-tests.json','passed on physical F401 from Flash')
        interrupts=read('hardware-f401-irq-tests.json','passed on physical F401')
        historical_hardware=any(digest!=hashlib.sha256((ROOT/name).read_bytes()).hexdigest()
            for report in (hardware,interrupts) for name,digest in report['sourceHashes'].items())
        if historical_hardware:
            assert compiler_regression is not None, 'Historical hardware reports need an explicit regression baseline'
            current_reports={row['report'] for row in compiler_regression['reports']}
            for filename in ('hardware-f401-flash-tests.json','hardware-f401-irq-tests.json'):
                assert filename not in current_reports, 'A current hardware job must never be treated as historical'
                archived=subprocess.check_output(['git','show',compiler_regression['baselineCommit']+':reports/'+filename],cwd=ROOT)
                assert json.loads(archived)==json.loads((ROOT/'reports'/filename).read_bytes()), 'Historical hardware evidence changed'
        lines += ['', ('## Исторические аппаратные пробы STM32F401xC' if historical_hardware else '## Реальная плата STM32F401xC'), '',
            ('Эти два старых исследовательских отчёта сохранены из базового коммита. Их исходники отличаются от текущих; результаты ниже не являются новым прогоном и не подтверждают изменённые образы. Свежие production-проверки приведены отдельно.' if historical_hardware else 'Исходники этих аппаратных проб совпадают с текущими.'), '',
            f"Flash: {hardware['summary']['images']} вычислительных образа / {hardware['summary']['checkedValues']} совпавших значений, Debug/Release.",
            f"NVIC: {interrupts['summary']['scenarios']} сценария / {interrupts['summary']['exceptionDeliveries']} аппаратных входов / {interrupts['summary']['checkedValues']} значений.",
            'Это отдельные настоящие аппаратные проверки: IRQ priority, nested/queued, MSP/PSP, local canaries и возврат в Thread mode.',
            'Периферийные таймеры, USB/DMA/FPU и аппаратная скорость не измерялись. Это явная исследовательская NVIC-проба; production-проверка приведена отдельно ниже.',
            'Стенд требует повторных согласованных чтений: наблюдались отдельные ошибки чтения, причина пока не локализована.',
            '[Методика и ограничения](../docs/F401_HARDWARE.md), [Flash](hardware-f401-flash-tests.json), [NVIC](hardware-f401-irq-tests.json).']
    if (ROOT/'reports/interrupt-tests.json').exists():
        production=read('interrupt-tests.json','passed production ISR with modeled exception entry/unstacking')
        physical=read('hardware-f401-interrupt-tests.json','passed production ISR on physical F401')
        regressions=regression_read('interrupt-regressions.json')
        for report in (production,physical):
            for name,digest in report['sourceHashes'].items():
                assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(),'Production IRQ report is stale: '+name
        for row in regressions['jobs']:
            assert row['reportSha256']==hashlib.sha256((ROOT/'reports'/row['report']).read_bytes()).hexdigest(),'IRQ regression report changed: '+row['report']
        summary=production['summary'];actual=physical['summary']
        lines += ['', '## Production iv/ics ICS_AUTO: F401', '',
            f"{summary['images']} образов через настоящий frontend/startup, {summary['contexts']} моделируемых контекста, {summary['independentValues']} независимых значений.",
            f"Отдельно на настоящем F401: {actual['images']} образа, {actual['scenarios']} сценария / {actual['exceptionDeliveries']} IRQ / {actual['checkedValues']} совпавших значений.",
            'Top-level procedure без параметров, SysTick/внешние IRQ; reserved/конфликты/непроверенные формы отклоняются MP004.',
            'Проверены ранний exit, nested/queued, MSP/PSP и локальные данные. FPU/периферия и аппаратная скорость не измерялись.',
            '| Production-проба | Debug Flash / RAM | Release Flash / RAM |', '|---|---:|---:|']
        for label,rows in [('program',production['targets']['STM32F401CC']['builds']),('unit',production['targets']['STM32F401CC']['builds'])]:
            prefix='unit-' if label=='unit' else '';a,b=rows[prefix+'debug'],rows[prefix+'release']
            lines += [f"| {label} | {a['flashBytes']} / {a['staticRamBytes']} | {b['flashBytes']} / {b['staticRamBytes']} |"]
        a,b=physical['cases'];lines += [f"| hardware NVIC | {a['flashBytes']} / {a['staticRamBytes']} | {b['flashBytes']} / {b['staticRamBytes']} |", '',
            (f'Изменения BIN после исправления компилятора перечислены в {regression_name}; аппаратные IRQ/NVIC/SysTick повторены.' if compiler_regression else 'Предыдущие сравниваемые BIN не изменились. Числа регрессионного отчёта относятся к записям хешей, включая повторные ссылки на один образ.'),
            '[Контракт и оставшиеся блокеры](../docs/INTERRUPTS.md), [регрессии](interrupt-regressions.json), [аппаратура](hardware-f401-interrupt-tests.json).']
        if physical.get('buildRevalidation'):
            lines += ['', 'Аппаратный прогон production IRQ выполнен ранее. При текущем изменении выполнена только повторная сборка: оба полных BIN совпали с образами аппаратного прогона; его исходные хеши сохранены отдельно. Плата повторно не запускалась.']
    if (ROOT/'reports/nvic-tests.json').exists():
        nvic=read('nvic-tests.json');hw=read('hardware-f401-nvic-tests.json','passed on physical F401')
        for report in (nvic,hw):
            for name,digest in report['sourceHashes'].items():
                assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(),'NVIC report is stale: '+name
        lines += ['', '## Собственный NVIC API F401', '',
            f"{nvic['summary']['images']} ARM-образов / {nvic['summary']['cases']} случаев: все 56 внешних векторов, включение/отключение, reserved и ошибочные значения.",
            'Проверены точные word-store в ISER/ICER, IVT-16 и барьеры отключения. Три повреждения ARM-инструкции обнаружены наблюдателем.',
            f"На плате: {hw['summary']['scenarios']} сценария / {hw['summary']['checkedValues']} совпавших значений, включая pending отключённого IRQ.",
            'Аппаратная проба использует TIM2/TIM3 через software pending; периферийные таймеры, GPIO и скорость не проверялись.',
            '[Контракт и ограничения](../docs/NVIC_F401.md), [ARM](nvic-tests.json), [плата](hardware-f401-nvic-tests.json).']
        if hw.get('buildRevalidation'):
            lines += ['', 'Аппаратный прогон NVIC API выполнен ранее. Текущая повторная сборка дала два идентичных полных BIN; аппаратный прогон не повторялся.']
    if (ROOT/'reports/systick-tests.json').exists():
        tick=read('systick-tests.json');legacy=read('systick-legacy-tests.json')
        attempts=json.loads((ROOT/'reports/systick-project-attempts.json').read_text(encoding='utf-8'))
        for report in (tick,legacy,attempts):
            for name,digest in report['sourceHashes'].items():
                assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(),'SysTick report is stale: '+name
        tick_sizes=[]
        for form in ('program','unit'):
            pair=[next(r for r in tick['images'] if r['target']=='STM32F401CC' and r['form']==form and r['profile']==profile) for profile in ('debug','release')]
            tick_sizes.append(('SysTick '+form,*pair))
        tick_sizes.append(('Производная копия uTiming',*[next(r for r in legacy['images'] if r['target']=='STM32F401CC' and r['profile']==profile) for profile in ('debug','release')]))
        tick_hardware=json.loads((ROOT/'reports/hardware-f401-systick-tests.json').read_text(encoding='utf-8'))
        if tick_hardware['status']=='passed on physical F401' and tick_hardware['hardwareTested']:
            for name,digest in tick_hardware['sourceHashes'].items():
                assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(),'Hardware SysTick report is stale: '+name
            hardware_note=f"Отдельно на F401 проверены {tick_hardware['summary']['scenarios']} сценариев / {tick_hardware['summary']['checkedValues']} значений настоящего SysTick."
        else:
            hardware_note='Аппаратная проверка SysTick не подтверждена; подробности в отдельном отчёте попытки. Прежние аппаратные IRQ-пробы не подтверждают поведение таймера.'
            if 'No debug probe detected' in tick_hardware.get('error',''):
                hardware_note+=' Последняя попытка: программатор не обнаружен, отказ до записи Flash.'
        lines += ['', '## SysTick F401: ограниченный MMIO-контракт', '',
            f"{tick['summary']['images']} ARM-образов / {tick['summary']['cases']} случаев, включая ошибочные входы до MMIO и три отрицательных контроля наблюдателя.",
            'Проверены word-доступы, CTRL read-to-clear COUNTFLAG, очистка VAL, RMW полей и барьеры. Модель не отсчитывает время и не доставляет IRQ.',
            f"Настоящий uTiming в производной копии: {legacy['summary']['images']} образов / {legacy['summary']['cases']} случаев / {legacy['summary']['checkedValues']} значений.",
            'В этой копии только reload изменён с $FFFFFFFF на $00FFFFFF после подтверждения пользователем ошибки исходника; оригинал и снимок неизменны.',
            '| Проба, все три F401 | Debug BIN / RAM | Release BIN / RAM |', '|---|---:|---:|',
            *[f"| {label} | {a['flashBytes']} / {a['staticRamBytes']} | {b['flashBytes']} / {b['staticRamBytes']} |"
              for label,a,b in tick_sizes], '',
            'Это байты полной пробы, включая runtime/startup/results, не размеры старого приложения. Аппаратная скорость не измерена.',
            hardware_note,
            *[f"Полный {row['id']} ({'производная копия с исправлением reload' if row['derivedCorrection'] else 'исходная копия'}): {row['status']}; {row.get('code','')} {row.get('path','')}:{row.get('line','')} — {row.get('diagnostic','')}" for row in attempts['projects']],
            '[Контракт](../docs/SYSTICK_F401.md), [ARM](systick-tests.json), [uTiming](systick-legacy-tests.json), [полные сборки](systick-project-attempts.json), [аппаратная проверка](hardware-f401-systick-tests.json).']
    if (ROOT/'reports/record-constant-tests.json').exists():
        constants=read('record-constant-tests.json')
        usb=json.loads((ROOT/'reports/record-constant-full-usb-attempt.json').read_text(encoding='utf-8'))
        for report in (constants,usb):
            for name,digest in report['sourceHashes'].items():
                assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(),'Record constant report is stale: '+name
        regression=regression_read('record-constant-regressions.json')
        for name,digest in regression['sourceHashes'].items():
            assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(),'Record regression is stale: '+name
        if compiler_regression is None:assert regression['primaryRegressionSha256']==hashlib.sha256((ROOT/'reports/interrupt-regressions.json').read_bytes()).hexdigest(),'Primary regression manifest changed'
        for row in regression['jobs']:
            assert row['reportSha256']==hashlib.sha256((ROOT/'reports'/row['report']).read_bytes()).hexdigest(),'Record regression input changed: '+row['report']
        summary=constants['summary']
        accepted=sum(c['frontendAccepted'] for p in corpus['projects'] for c in p['configurations'])
        total=sum(c['sourceModules'] for p in corpus['projects'] for c in p['configurations'])
        lines += ['', '## Позиционные константы record', '',
            f"{summary['nativeImages']} образов mikroPascal и {summary['armPascalImages']} ARM Pascal, {summary['checkedValues']} совпавших значений на шести CPU.",
            'Проверены полные байты, выравнивание4/2/1, дополнительный терминатор массива Char, packed-запись и размещение констант во Flash. Три отрицательные сборки подтверждают readonly для поля/Inc/VAR.',
            'Включены точные объявления hid/device/string-дескрипторов из копии ServoEEPROM/USBdsc. На этом раннем этапе полного USBdsc ещё не было; последующая поддержка readonly-указателей и текущая диагностика описаны ниже.',
            'Обычные записи сравнивались с native default, без перебора SSA/оптимизаций. Packed — собственное расширение, проверенное независимыми байтами. Скорость и USB-аппаратура не измерялись.',
            '', '| CPU, program-проба | Native BIN | Debug BIN | Release BIN | Native RAM | Release RAM |',
            '|---|---:|---:|---:|---:|---:|']
        for name,target in constants['targets'].items():
            a,b,c=[target['program'][profile] for profile in ('native','debug','release')]
            lines += [f"| {name} | {a['flashBytes']} | {b['flashBytes']} | {c['flashBytes']} | {a['staticRamBytes']} | {c['staticRamBytes']} |"]
        lines += ['', 'Размеры в байтах относятся к целой вычислительной пробе, включая startup/runtime/results; это не размер старого приложения.',
            f"Повторная инвентаризация: {accepted}/{total} модулей приняты frontend. Полный ServoEEPROM теперь блокирует внешний callback ABI в uUSBOTGCDC401:37 (MP018). Это не аппаратная или полная программная совместимость USB.",
            f"Дополнительно повторены {regression['summary']['reports']} регрессионных отчётов; число совпавших записей хешей образов — {regression['summary']['baselineImageHashEntriesMatched']} при сравнении с предыдущим этапом (включая повторные ссылки). Локальные переменные, WITH, записи и перегрузки операторов проверены отдельно. Способ актуальной аппаратной проверки указан в соответствующих аппаратных отчётах и в текущем регрессионном манифесте.",
            '[Контракт](../docs/RECORD_CONSTANTS.md), [проверки констант](record-constant-tests.json), [регрессии](record-constant-regressions.json), [попытка полного USBdsc](record-constant-full-usb-attempt.json), спорный пунктSD23.']
    if (ROOT/'reports/named-byte-constant-tests.json').exists():
        named=read('named-byte-constant-tests.json');legacy_usb=read('legacy-usb-descriptor-tests.json')
        named_reg_name=regression_name if compiler_regression else ('const-pointer-regressions.json' if (ROOT/'reports/const-pointer-regressions.json').exists() else 'named-byte-regressions.json')
        named_reg=regression_read(named_reg_name)
        for report in (named,legacy_usb,named_reg):
            for name,digest in report['sourceHashes'].items():
                assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(),'Named Byte report is stale: '+name
        for row in named_reg['reports']:
            assert row['reportSha256']==hashlib.sha256((ROOT/'reports'/row['report']).read_bytes()).hexdigest(),'Named Byte regression input changed: '+row['report']
        ns=named['summary'];ls=legacy_usb['summary']
        lines += ['', '## Char-константы в Byte-массивах и полный модуль дескрипторов H743', '',
            f"{ns['images']} образов ({ns['nativeImages']} native +{ns['armPascalImages']} ARM Pascal), {ns['checkedValues']} совпавших значений: все256 Char-кодов, массивы с ёмкостью/диапазоном и67 байт configDescriptor1 из копии ServoEEPROM.",
            'Char сохраняет свой тип; числовой код подставляется только в проверенном Byte-инициализаторе. Проверены readonly-отказы и отсутствие подстановки непроверенного импортированного значения.',
            f"Отдельно целиком собран неизменённый RFGrountH743/USB/uUSBDescCDC: {ls['images']} образов, {ls['checkedValues']} значений, шесть массивов и адреса Flash на всех шести целях.",
            'Этот модуль содержит только данные. USB-драйвер, протокол и физическая периферия не исполнялись; полные старые приложения пока не собраны.', '',
            '| CPU | Char→Byte native BIN/RAM | Char→Byte Release BIN/RAM | Полный unit native BIN/RAM | Полный unit Release BIN/RAM |',
            '|---|---:|---:|---:|---:|']
        for name,target in named['targets'].items():
            a,b=target['program']['native'],target['program']['release']
            c,d=legacy_usb['targets'][name]['native'],legacy_usb['targets'][name]['release']
            lines += [f"| {name} | {a['flashBytes']}/{a['staticRamBytes']} | {b['flashBytes']}/{b['staticRamBytes']} | {c['flashBytes']}/{c['staticRamBytes']} | {d['flashBytes']}/{d['staticRamBytes']} |"]
        lines += ['', 'Размеры включают вычислительную обёртку, startup/runtime и результаты. Native — стандартный режим, ARM Pascal — Release. Скорость не измерялась.',
            'Полный ServoEEPROM/USBdsc прошёл Char→Byte:48; последующий блокер ^const char:95 снят, результаты приведены ниже. Полный ServoEEPROM по-прежнему требует собственного USB API вместо внешних callbacks uUSBOTGCDC401:37. UART/DMA остаются отдельным блокером GozStend.',
            f"Матрица frontend: {accepted}/{total}. Для RFGrountH743 теперь10/20; из новых успехов полный модуль uUSBDescCDC проверен отдельно, но это не полная сборка приложения.",
            f"Регрессионная сверка: {named_reg['summary']['reports']} отчётов, {named_reg['summary']['baselineImageHashEntriesMatched']} совпавших записей хешей существующих образов против {named_reg['baselineCommit'][:7]}; записи включают повторные ссылки. Новые образы и аппаратные результаты описаны отдельно ниже.",
            f'[Контракт](../docs/NAMED_BYTE_CONSTANTS.md), [Char→Byte](named-byte-constant-tests.json), [полный модуль](legacy-usb-descriptor-tests.json), [регрессии]({named_reg_name}).']
    if (ROOT/'reports/const-pointer-investigation.json').exists():
        cp=read('const-pointer-investigation.json');ct=read('legacy-usb-table-investigation.json')
        for report in (cp,ct):
            for name,digest in report['sourceHashes'].items():
                assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(),'Const-pointer investigation is stale: '+name
        assert ct['legacyUnitSha256']==hashlib.sha256((ROOT/ct['legacyUnit']).read_bytes()).hexdigest()
        cs=cp['summary'];ts=ct['summary']
        lines += ['', '## Исследование ^const: native-защита неполна', '',
            f"Проверок: {cs['cases']} на 6 CPU в 3 режимах; {cs['compiledImages']} скомпилированных образов, {cs['completedImages']} штатных исполнений, {cs['checkedValues']} проверенных значений, {cs['compileRejections']} отказа прямой записи и {cs['protectedFlashWriteAttempts']} попыток записи во Flash через обход qualifier/VAR.",
            'Это отдельное исследование mikroPascal, выполненное до реализации. Последующая ограниченная поддержка ARM Pascal описана ниже.',
            'Указатель занимает 4 байта в RAM и может менять адрес; const P:^Byte побайтово совпал с var P:^const Byte. Native разрешает адрес RAM в ^const.',
            'Прямое P^:=... запрещено, но присвоение обычному указателю и передача P^ в VAR Byte обходят запрет. В RAM запись исполняется; запись во Flash останавливает защита эмулятора. Это не аппаратный тест реакции Flash и не поведение, которое следует молча повторять.',
            f"Дополнительно полный неизменённый ServoEEPROM/USBdsc проверен native: {ts['images']} образов, {ts['checkedValues']} значения; таблицы 4/16 байт, 5 адресов и все 155 байт дескрипторов. Выполнялось только заполнение адресов и чтение, USB-драйвер/периферия не запускались.",
            'По результатам исследования реализовано ограниченное readonly-представление ^const Char с запретами записи и передачи изменяемого VAR. Различия и ещё не поддержанные формы записаны в SD24.',
            '[Разбор и план](../docs/NATIVE_CONST_POINTERS.md), [малые пробы](const-pointer-investigation.json), [полный USBdsc native](legacy-usb-table-investigation.json).']
    if (ROOT/'reports/const-pointer-tests.json').exists():
        readonly=read('const-pointer-tests.json')
        hardware=read('hardware-f401-const-pointer-tests.json','passed on physical F401')
        current=regression_read('const-pointer-regressions.json')
        for report in (readonly,hardware,current):
            for name,digest in report['sourceHashes'].items():
                assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(),'Readonly report is stale: '+name
        assert hardware['softwareReportSha256']==hashlib.sha256((ROOT/'reports/const-pointer-tests.json').read_bytes()).hexdigest()
        assert readonly['nativeReferenceSha256']==hashlib.sha256((ROOT/'reports/legacy-usb-table-investigation.json').read_bytes()).hexdigest()
        rs=readonly['summary'];hs=hardware['summary']
        lines += ['', '## Реализованы readonly-указатели Char и полный Servo USBdsc', '',
            f"{rs['images']} ARM-образов Debug/Release на шести CPU, {rs['checkedValues']} проверенных значений, {rs['negativeBuilds']} отрицательных сборок. Полный неизменённый ServoEEPROM/USBdsc входит в эту матрицу.",
            'Проверены все256 кодов Char, таблицы с шагом4, Inc/Dec, явные приведения, импорт и RAM-представление. Прямые запись/VAR и неявная потеря qualifier отклоняются. Чтение дескрипторов наблюдается как byte-load из Flash.',
            'Это readonly-представление, не гарантия Flash-происхождения или абсолютной неизменности: RAM может меняться через другой alias. Явное получение числового адреса не является защитой памяти. Не проверенные aliases/локальные объявления/параметры/другие типы отклоняются.',
            f"Физический F401: {hs['images']} образов, {hs['checkedValues']} совпавших значений с адресами; DeviceID0x423, Flash256КБ, CFSR/HFSR=0. Прочитаны одинаковые копии образа/результатов. Только вычисления и USB_Init_desc; USB-периферия не запускалась.", '',
            '| CPU | Полный USBdsc Debug BIN/RAM | Release BIN/RAM |', '|---|---:|---:|']
        for name,profiles in readonly['legacy'].items():
            a,b=profiles['debug'],profiles['release']
            lines += [f"| {name} | {a['flashBytes']}/{a['staticRamBytes']} | {b['flashBytes']}/{b['staticRamBytes']} |"]
        lines += ['', 'Для F401 native default:1488/712байт, ARM Pascal Release:1485/832. Это размер вычислительной пробы с startup/runtime/results, не полного приложения; скорость не измерялась.',
            f"Текущая регрессия: {current['summary']['reports']} отчётов, {current['summary']['baselineImageHashEntriesMatched']} совпавших записей хешей существующих образов против {current['baselineCommit'][:7]}. Исходный этап добавил сборку полного USBdsc. Текущий манифест отдельно учитывает совпавшие и изменившиеся BIN; факт новых аппаратных запусков указан для каждого задания.",
            'Полный ServoEEPROM остаётся на внешних callbacks uUSBOTGCDC401:37. Актуальная попытка GozStend приведена в разделе интеграции serial sbit ниже. Полных старых приложений пока нет.',
            '[Контракт](../docs/CONST_POINTERS.md), [ARM](const-pointer-tests.json), [физический F401](hardware-f401-const-pointer-tests.json), [регрессии](const-pointer-regressions.json).']
    if (ROOT/'reports/usb-device-state-tests.json').exists():
        state=read('usb-device-state-tests.json')
        physical=read('hardware-f401-usb-state-tests.json','passed on physical F401')
        for report in (state,physical):
            for name,digest in report['sourceHashes'].items():
                assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(),'USB state report is stale: '+name
        assert physical['softwareReportSha256']==hashlib.sha256((ROOT/'reports/usb-device-state-tests.json').read_bytes()).hexdigest()
        ss=state['summary'];ps=physical['summary']
        lines += ['', '## Первый компонент собственного USB-unit: состояние устройства', '',
            f"{ss['images']} ARM-образов, {ss['transitionsPerImage']} переходов на образ, {ss['checkedValues']} значений на шести CPU. Физический F401: {ps['images']} образа, {ps['checkedValues']} совпавших значений, CFSR/HFSR=0.",
            'Проверены reset/address/configuration после подтверждённых событий, сохранение состояния при отказе и проверка полного Word до сужения. Это вычислительный модуль, не USB-драйвер: EP0, периферия и обмен с хостом ещё не реализованы. Старый LED-предикат автоматически не заменён.',
            'F401 полная тестовая проба: Debug4673/5708, Release4049/5684байт BIN/RAM, включая входные данные и1390 результатов. Эти размеры не относятся к готовому USB-стеку; скорость не измерялась.',
            'В исходном USB API отдельно записаны AUD02 (адрес против конфигурации) и AUD03 (неограниченное ожидание отправки). Они не объявлены дефектами компилятора. Сохранены ссылки на исходники и семь участков листинга.',
            '[Контракт](../docs/USB_DEVICE_STATE.md), [аудит и план](../docs/USB_REPLACEMENT_PLAN.md), [ARM](usb-device-state-tests.json), [физический F401](hardware-f401-usb-state-tests.json).']
    if (ROOT/'reports/hardware-f401-usb-setup-tests.json').exists():
        setup=read('usb-setup-tests.json');physical=read('hardware-f401-usb-setup-tests.json','passed on physical F401')
        for report in (setup,physical):
            assert report['fpcSha256']==hashlib.sha256((ROOT/'fpc-arm/source/compiler/ppcrossarm.exe').read_bytes()).hexdigest()
            for name,digest in report['sourceHashes'].items():
                assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(),('USB SETUP source stale',name)
        assert physical['softwareReportSha256']==hashlib.sha256((ROOT/'reports/usb-setup-tests.json').read_bytes()).hexdigest()
        ss=setup['summary'];hs=physical['summary']
        lines += ['', '## Декодер USB SETUP и план стандартных запросов', '',
            f"{ss['images']} ARM-образов, {ss['casesPerProfile']} различных случаев на профиль, {ss['checkedValues']} проверенных значений. На физическом F401 отдельно {hs['images']} образа/{hs['checkedValues']} значений.",
            'Проверены восемь отдельных byte-load, неверная длина/nil, состояния и планы GET_STATUS/SET_ADDRESS/GET_DESCRIPTOR/GET_CONFIGURATION/SET_CONFIGURATION. Адрес применяется после Status, конфигурация до Status; здесь формируется только план.',
            'Это чистые вычисления, не обмен USB. Связку компонентов дескрипторов/EP0, CDC и аппаратный OTG FS слой ещё предстоит закончить. Скорость USB не измерялась.',
            '[Контракт](../docs/USB_SETUP.md), [ARM](usb-setup-tests.json), [физический F401](hardware-f401-usb-setup-tests.json).']
    if (ROOT/'reports/hardware-f401-usb-ep0-tests.json').exists():
        ep0=read('usb-ep0-tests.json');physical=read('hardware-f401-usb-ep0-tests.json','passed on physical F401')
        audit=read('usb-ep0-evidence-audit.json')
        for report in (ep0,physical):
            assert report['fpcSha256']==hashlib.sha256((ROOT/'fpc-arm/source/compiler/ppcrossarm.exe').read_bytes()).hexdigest()
            for name,digest in report['sourceHashes'].items():
                assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(),('USB EP0 source stale',name)
        for name,digest in audit['inputReports'].items():
            assert digest==hashlib.sha256((ROOT/'reports'/name).read_bytes()).hexdigest(),('USB EP0 audit stale',name)
        for name,digest in audit['sourceHashes'].items():
            assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(),('USB EP0 auditor stale',name)
        assert physical['softwareReportSha256']==hashlib.sha256((ROOT/'reports/usb-ep0-tests.json').read_bytes()).hexdigest()
        es=ep0['summary'];hs=physical['summary']
        lines += ['', '## Вычислительная модель USB EP0', '',
            f"{es['images']} ARM-образа, {es['casesPerProfile']} сценария на профиль, {es['checkedValues']} проверенных значений. Физический F401: {hs['images']} образа, {hs['checkedValues']} значений; все поля каждого пакета сверены с независимым списком-эталоном.",
            'Проверены короткие/ZLP ответы, повтор без ACK, ошибочные и устаревшие токены, потеря последнего ACK, отмена/STALL, границы Word и переполнение поколения. Пограничные тесты задают Sent около конца и не выполняют все предыдущие пакеты длинной передачи.',
            'Это RAM-вычисления, без USB-регистров и передачи байтов по шине. Control-write, связка компонентов, CDC и OTG FS ещё предстоят. Такты и скорость USB не измерялись.',
            '[Контракт](../docs/USB_EP0.md), [ARM](usb-ep0-tests.json), [физический F401](hardware-f401-usb-ep0-tests.json), [аудит](usb-ep0-evidence-audit.json).']
    if (ROOT/'reports/hardware-f401-usb-descriptor-tests.json').exists():
        descriptors=read('usb-descriptor-tests.json');physical=read('hardware-f401-usb-descriptor-tests.json','passed on physical F401')
        audit=read('usb-descriptor-evidence-audit.json')
        for report in (descriptors,physical):
            assert report['fpcSha256']==hashlib.sha256((ROOT/'fpc-arm/source/compiler/ppcrossarm.exe').read_bytes()).hexdigest()
            for collection in ('sourceHashes','legacyHashes'):
                for name,digest in report[collection].items():
                    assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(),('USB descriptor source stale',name)
        for name,digest in audit['inputReports'].items():
            assert digest==hashlib.sha256((ROOT/'reports'/name).read_bytes()).hexdigest(),('USB descriptor audit stale',name)
        for name,digest in audit['sourceHashes'].items():
            assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(),('USB descriptor auditor stale',name)
        assert physical['softwareReportSha256']==hashlib.sha256((ROOT/'reports/usb-descriptor-tests.json').read_bytes()).hexdigest()
        ds=descriptors['summary'];hs=physical['summary']
        lines += ['', '## Выбор дескрипторов ServoEEPROM и H743', '',
            f"{ds['images']} ARM-образа, {ds['spanScenarios']} сценариев заголовков, по {ds['lookupRequestsPerLegacyUnit']} запросов к двум неизменённым старым unit; {ds['checkedValues']} значений. Физический F401: {hs['images']} образа/{hs['checkedValues']} значений без расхождений.",
            'Проверены типы/длины/вместимость, LANGID, nil и переполнение адресного диапазона, точный порядок Byte-чтений без записи входа, адреса и байты старых констант. Каталог ограничен одной конфигурацией и тремя текстами одного языка.',
            'Это чтение данных и вычисления. Дерево интерфейсов/endpoint, Unicode, CDC, аппаратная передача и enumeration не проверены. Данные H743 на F401 не означают исполнение старого H743-приложения.',
            '[Контракт](../docs/USB_DESCRIPTORS.md), [ARM](usb-descriptor-tests.json), [физический F401](hardware-f401-usb-descriptor-tests.json), [аудит](usb-descriptor-evidence-audit.json).']
    if (ROOT/'reports/hardware-f401-usb-descriptor-transfer-tests.json').exists():
        transfer=read('usb-descriptor-transfer-tests.json');physical=read('hardware-f401-usb-descriptor-transfer-tests.json','passed on physical F401')
        audit=read('usb-descriptor-transfer-evidence-audit.json')
        for report in (transfer,physical):
            assert report['fpcSha256']==hashlib.sha256((ROOT/'fpc-arm/source/compiler/ppcrossarm.exe').read_bytes()).hexdigest()
            for collection in ('sourceHashes','legacyHashes'):
                for name,digest in report[collection].items():
                    assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(),('USB descriptor transfer source stale',name)
        for name,digest in audit['inputReports'].items():
            assert digest==hashlib.sha256((ROOT/'reports'/name).read_bytes()).hexdigest(),('USB transfer audit stale',name)
        for name,digest in audit['sourceHashes'].items():
            assert digest==hashlib.sha256((ROOT/name).read_bytes()).hexdigest(),('USB transfer auditor stale',name)
        assert physical['softwareReportSha256']==hashlib.sha256((ROOT/'reports/usb-descriptor-transfer-tests.json').read_bytes()).hexdigest()
        ts=transfer['summary'];hs=physical['summary']
        calls=sum(r['execution']['payloadAccess']['calls'] for r in transfer['images'])
        lines += ['', '## Связка GET_DESCRIPTOR с передачей payload в буфер', '',
            f"{ts['images']} ARM-образа, {ts['scenarios']} сценария, {ts['checkedValues']} значений. Отдельно физический F401: {hs['images']} образа/{hs['checkedValues']} значений без расхождений.",
            f"В {calls} вызовах NextIN дополнительно проверены фактические Byte-чтения выбранного view и Byte-записи назначения: правильные Offset/Count, отсутствие доступа к payload при отказе и нулевом пакете.",
            'SETUP, выбор неизменённых дескрипторов ServoEEPROM, усечение wLength, повтор, ACK/Status и отмена соединены. Проверены буферы, пересечения областей, токены и каждый байт ответа. Это RAM/Flash-вычисления, без USB-периферии и обмена по кабелю.',
            'Остальные стандартные запросы и применение адреса/конфигурации вынесены в отдельный ArmUSBStandardControl. Control-write, CDC и OTG FS остаются дальнейшими этапами.',
            '[Контракт](../docs/USB_DESCRIPTOR_TRANSFER.md), [ARM](usb-descriptor-transfer-tests.json), [физический F401](hardware-f401-usb-descriptor-transfer-tests.json), [аудит](usb-descriptor-transfer-evidence-audit.json).']
    if compiler_regression and regression_name=='extraction-regressions.json':
        fix=read('record-extraction-after.json');fs=fix['summary'];rs=compiler_regression['summary']
        classification=read('extraction-image-classification.json','classified')
        assert classification['regressionReportSha256']==hashlib.sha256((ROOT/'reports/extraction-regressions.json').read_bytes()).hexdigest()
        assert fix['fpcSha256']==compiler_regression['fpcSha256']
        lines += ['', '## Исправление извлечения полей Word в оптимизаторе ARM', '',
            'FPC 3.2.2 терял ROR при объединении UXTH. Неверный выбор соседнего Word воспроизведён на физическом F401; это отдельный подтверждённый дефект FPC, не приписывается mikroPascal.',
            f"После исправления: {fs['images']} образов, {fs['checkedValues']} значений в эмуляции, {fs['hardwareValues']} на плате; расхождений нет. До исправления расширенный набор находил560 расхождений.",
            f"Актуальная регрессия нового компилятора: {rs['reports']} отчётов, {rs['baselineImageHashEntriesMatched']} совпавших и {rs['changedImageHashEntries']} изменившихся записей хешей образов. Повторено {rs['physicalJobs']} аппаратных заданий. Старые interrupt/record-constant/const-pointer-regressions.json сохраняют историю предыдущих этапов; текущие связи проверяются по extraction-regressions.json.",
            f"Побайтово проверены все{classification['summary']['changedEntries']} изменившихся записей: в прежних пробах отличается только дата идентификации компилятора. Исполняемый код этих прежних проб не изменился. У нового регрессионного примера изменились инструкции, исправляющие результат. Полные SHA образов сохраняются.",
            '[Разбор](../docs/ARM_EXTRACTION_FIX.md), [проверка после исправления](record-extraction-after.json), [текущие регрессии](extraction-regressions.json).']
    if compiler_regression and regression_name in ('thumb-regressions.json','serial-sbit-regressions.json'):
        fixed=read('thumb-stack-tests.json');physical=read('hardware-f401-thumb-stack-tests.json','passed on physical F401')
        evidence_prefix='serial-sbit' if regression_name=='serial-sbit-regressions.json' else 'thumb'
        classification=read(evidence_prefix+'-image-classification.json','classified');audit=read(evidence_prefix+'-evidence-audit.json')
        assert classification['regressionReportSha256']==hashlib.sha256((ROOT/'reports'/regression_name).read_bytes()).hexdigest()
        for name,digest in audit['inputReports'].items():assert hashlib.sha256((ROOT/'reports'/name).read_bytes()).hexdigest()==digest,name
        for report in (fixed,physical):
            assert report['fpcSha256']==compiler_regression['fpcSha256']
            for name,digest in report['sourceHashes'].items():assert hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==digest,name
        assert physical['softwareReportSha256']==hashlib.sha256((ROOT/'reports/thumb-stack-tests.json').read_bytes()).hexdigest()
        fs=fixed['summary'];rs=compiler_regression['summary'];cs=classification['summary']
        lines += ['', '## Исправления локальной памяти ARMv6-M', '',
          'Выявлены два независимых дефекта FPC3.2.2: недооценка стека после распределения регистров и потеря постоянного смещения при индексировании локального массива. В первом случае повреждался адрес возврата, во втором — соседняя переменная.',
          'Кадр Thumb1 теперь выделяется по фактическому размеру. Для входных стековых параметров сохраняется R7 с исходным SP. Исправленная ссылка массива сохраняет вычисленное смещение.',
          f"{fs['images']} новых ARM-образов/{fs['checkedValues']} выходных значений; Debug/Release, шесть CPU. Проверены длинные процедуры, рекурсия, большой локальный массив, UInt64/VAR/record и возврат записи. Физический F401: {physical['summary']['images']} контрольных образов. Физический G030 не проверялся.",
          f"Новая регрессия: {rs['reports']} отчётов, {rs['physicalJobs']} аппаратных заданий, {rs['baselineImageHashEntriesMatched']} совпавших и {rs['changedImageHashEntries']} изменившихся записей хешей. Сопоставлены {cs['pairedBinariesCompared']} пары полных BIN; отсутствующих baseline-образов: {cs['missingBaselineImages']}. Изменения кода не выдаются за тождественные старым образам.",
          'Предыдущее исправление UXTH также повторно проверено в record-extraction-after.json. extraction-regressions.json и его классификация сохраняют исторические результаты предыдущего компилятора.',
          f'[Разбор](../docs/THUMB_STACK_FIX.md), [регрессии]({regression_name}), [образы]({evidence_prefix}-image-classification.json), [аудит]({evidence_prefix}-evidence-audit.json).']
    if (ROOT/'reports/hardware-f401-usb-standard-control-tests.json').exists():
        software=read('usb-standard-control-tests.json');physical=read('hardware-f401-usb-standard-control-tests.json','passed on physical F401');audit=read('usb-standard-control-evidence-audit.json')
        assert physical['softwareReportSha256']==hashlib.sha256((ROOT/'reports/usb-standard-control-tests.json').read_bytes()).hexdigest()
        for name,digest in audit['inputReports'].items():assert hashlib.sha256((ROOT/'reports'/name).read_bytes()).hexdigest()==digest,name
        for report in (software,physical):
            assert report['fpcSha256']==compiler_regression['fpcSha256']
            for name,digest in report['sourceHashes'].items():assert hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==digest,name
        lines += ['', '## Стандартные запросы и отложенные изменения состояния USB', '',
          f"{software['summary']['images']} ARM-образов/{software['summary']['checkedValues']} значений. Физический F401: {physical['summary']['images']} образов/{physical['summary']['checkedValues']} значений.",
          'GET_STATUS/GET_CONFIGURATION используют постоянный буфер контекста; SET_ADDRESS применяется после ACK Status IN; SET_CONFIGURATION ждёт явного результата операции класса. Проверены отмена, сброс, старые и повторные токены, отказ класса и буферы.',
          'Операции класса в тестах задаются явными true/false. USB-класс, control-write, OTG FS и обмен по кабелю не реализованы этим unit; полные Servo/Goz по-прежнему не собраны.',
          '[Контракт](../docs/USB_STANDARD_CONTROL.md), [ARM](usb-standard-control-tests.json), [физический F401](hardware-f401-usb-standard-control-tests.json).']
    if (ROOT/'reports/serial-bit-tests.json').exists():
        serial=read('serial-bit-tests.json')
        assert not serial['hardwareTested']
        assert serial['fpcSha256']==hashlib.sha256((ROOT/'fpc-arm/source/compiler/ppcrossarm.exe').read_bytes()).hexdigest()
        for collection in ('sourceHashes','legacyHashes'):
            for path,digest in serial[collection].items():
                assert digest==hashlib.sha256((ROOT/path).read_bytes()).hexdigest(),('Serial register evidence stale',path)
        lines += ['', '## Ограниченный слой USART1/DMA2 F401', '',
          f"{serial['summary']['scenarios']} сценария в каждом из {serial['summary']['images']} образов F401CC/RC/RE Debug/Release; {serial['summary']['checkedValues']} проверенных значений. Шесть неподдержанных сборок отклонены; две намеренно ошибочные копии обнаружены моделью.",
          'Проверены ARM-транзакции чтения, bit-band RW, W1C DMA и W0C USART. Это эмуляция MMIO, не аппаратный UART/DMA. Интеграция в legacy sbit и повторная полная попытка сборки приведены отдельно ниже.',
          '[Контракт](../docs/SERIAL_BITS_F401.md), [отчёт](serial-bit-tests.json).']
    if (ROOT/'reports/serial-sbit-tests.json').exists():
        serial=read('serial-sbit-tests.json')
        assert not serial['hardwareTested']
        assert serial['fpcSha256']==hashlib.sha256((ROOT/'fpc-arm/source/compiler/ppcrossarm.exe').read_bytes()).hexdigest()
        for path,digest in serial['sourceHashes'].items():
            assert digest==hashlib.sha256((ROOT/path).read_bytes()).hexdigest(),('Serial sbit evidence stale',path)
        lines += ['', '## Старый синтаксис sbit для USART1/DMA2', '',
          f"{serial['summary']['scenarios']} сценария в каждом из {serial['summary']['images']} ARM-образов; {serial['summary']['checkedValues']} проверенных значений. Чтения, IF/NOT/WHILE/UNTIL, все256 значения Byte и граничные DWord проверены моделью транзакций.",
          'Доступ к неизвестным битам, чтение HIFCR и запись HISR отклоняются. Защита областей видимости сохранена. USART/DMA на физической плате не запускались.',
          'GozStend с явной производной поправкой SysTick прошёл прежний MP022 и дошёл до FPC: главный модуль не видит HX711Realtime и другие имена; также выдан Unexpected end of file. Требуются отдельные пробы видимости модулей и комментариев, а не неявное исправление оригинала.',
          '[Контракт](../docs/SERIAL_SBIT_INTEGRATION.md), [ARM](serial-sbit-tests.json), [полные попытки](systick-project-attempts.json).']
    lines+=['','## Воспроизведение и исходные данные','',
            '```bat',
            'python tools\\build_test_emulator.py',
            'python tests\\run_targets.py',
            'python tests\\compare_targets.py',
            'python tests\\compare_sizes.py',
            'python tests\\compare_speed.py',
            'python tests\\compare_native_optimization.py',
            'python tests\\compare_word_format.py',
            'python tests\\verify_word_format.py',
            'python tests\\run_ascii.py',
            'python tests\\run_characters.py',
            'python tests\\run_cli_module.py',
            'python tests\\run_pointers.py',
            'python tests\\run_pwm_module.py',
            'python tests\\run_cli_pwm.py',
            'python tests\\compare_cli_pwm.py',
            'python tests\\record_char_range_oracle.py',
            'python tests\\run_char_storage.py',
            'python tests\\run_scalar_arrays.py',
            'python tests\\run_crc16.py',
            'python tests\\compare_crc16.py',
            'python tests\\investigate_crc16_bounds.py',
            'python tests\\run_crc16_fix.py',
            'python tests\\record_memory_copy.py',
            'python tests\\run_memory_copy.py',
            'python tests\\run_memory_counts.py',
            'python tests\\run_record_layout.py',
            'python tests\\run_variant_strings.py',
            'python tests\\investigate_packed_alignment.py',
            'python tests\\run_operators.py',
            'python tests\\run_record_constants.py',
            'python tests\\run_const_pointers.py',
            'python tools\\audit_usb_replacement.py',
            'python tests\\run_usb_device_state.py',
            'python tests\\refresh_const_pointer_regressions.py',
            'python tests\\run_legacy_usb_descriptors.py',
            'python tests\\investigate_const_pointers.py',
            'python tests\\investigate_legacy_usb_tables.py',
            'python tests\\check_record_constant_projects.py',
            'python tests\\refresh_interrupt_regressions.py --force',
            'python tests\\refresh_record_constant_regressions.py',
            'python tests\\run_usb_queue.py',
            'python tests\\investigate_callback_abi.py',
            'python tests\\run_callbacks.py',
            'python tests\\run_callback_units.py',
            'python tests\\investigate_with.py',
            'python tests\\run_local_lifetimes.py',
            'python tests\\run_string_constants.py',
            'python tests\\run_string_imports.py',
            'python tests\\run_char_calls.py',
            'python tests\\run_byte_constants.py',
            'python tests\\run_signed_hex.py',
            'python tests\\run_scoped_aliases.py',
            'python tests\\run_record_members.py',
            'python tests\\investigate_float_format.py',
            'python tests\\investigate_float_rounding.py',
            'python tests\\run_float_format.py',
            'python tests\\run_soft_rounding_control.py',
            'python tests\\investigate_bits.py',
            'python tests\\run_gpio.py',
            'python tests\\run_sbit_bindings.py',
            'python tests\\run_sbits.py',
            'python tests\\run_sbit_shift.py',
            'python tests\\run_ram_bits.py',
            'python tests\\run_bit_conditions.py',
            'python tests\\run_gpioc.py',
            'python tests\\run_gpio_library.py',
            'python tests\\run_runtime_libraries.py',
            'python tests\\investigate_ram_parameter.py',
            'python tools\\render_comparison.py',
            '```','',
            '- [Все CPU, размеры и вычислительные измерения](target-comparison.json)',
            '- [Проверка ядра и Object Pascal](target-tests.json)',
            '- [Размеры G030](code-size-comparison.json)',
            '- [Вычислительные измерения G030](code-speed-comparison.json)',
            '- [Матрица старых проектов](corpus-matrix.json)',
            '- [Именованные строки между модулями](string-alias-tests.json)',
            '- [Фиксированные строковые параметры, включая ограничения размеров](fixed-string-tests.json)',
            '- [Размеры строк через локальные константы](string-capacity-tests.json)',
            '- [Unsigned Length(s)-1 и границы циклов](string-last-index-tests.json)',
            '- [Исследование Char: два расхождения, перевод не включён](character-investigation.json)',
            '- [Записи и независимые строки](record-string-tests.json)',
            '- [Типизированные строковые поля записей](record-field-tests.json)',
            '- [Константная конкатенация и ASCII-коды](constant-string-tests.json)',
            '- [Конкатенация переменных и проверки границ](variable-concat-tests.json)',
            '- [Нативный сбой безразмерной конкатенации](concat-alias-investigation.json)',
            '- [Прямые Char-буферы и WordToStr/Ltrim](direct-char-buffer-tests.json)',
            '- [Полный диапазон Word и сравнение алгоритмов](word-format-comparison.json)',
            '- [Проверка внедрённой реализации](word-format-production.json)',
            '- [ASCII и неизменённая функция разбора Word из ServoEEPROM](ascii-tests.json)',
            '- [Сохранённый Char и все 256 значений](scalar-char-tests.json)',
            '- [Полный uCLI6 с тестовыми USB/PWM](cli-module-tests.json)',
            '- [Скалярные указатели между модулями](pointer-tests.json)',
            '- [Настоящий uPWM: запуск и отказы сохранения](pwm-module-tests.json)',
            '- [Совместное исполнение настоящих uCLI6 и uPWM](cli-pwm-tests.json)',
            '- [Инструкции CLI+PWM, включая mikroPascal O5+SSA](cli-pwm-speed.json)',
            '- [Нативная раскладка Char-диапазонов и полей](char-range-oracle.json)',
            '- [Поддержанные Char-диапазоны и поля записей](char-storage-tests.json)',
            '- [Char aliases, ненулевые диапазоны и VAR](char-alias-tests.json)',
            '- [Типизированные элементы Char и возврат символа](char-element-tests.json)',
            '- [Фиксированные скалярные массивы](scalar-array-tests.json)',
            '- [Неизменённые CRC16 из Aero15t и GOZ](crc16-tests.json)',
            '- [Инструкции CRC16, включая mikroPascal O5+SSA](crc16-speed.json)',
            '- [Исследование граничного дефекта CRC16](crc16-boundary-investigation.json)',
            '- [Проверка явного исправления счётчика CRC16](crc16-count-fix-tests.json)',
            '- [Нативная семантика memcpy](memory-copy-oracle.json)',
            '- [memcpy и неизменённый ControllerFinite](memory-copy-tests.json)',
            '- [Границы счётчика и байтовые обращения memcpy](memory-count-tests.json)',
            '- [Инструкции memcpy, длины и смещения](memory-speed.json)',
            '- [Два проверенных варианта memcpy](memory-variants.json)',
            '- [Проверка установленной оптимизации memcpy](memory-production.json)',
            '- [Параметры CPU и источники](../docs/CPU_TARGETS.md)','',
            'JSON содержит SHA исходников, прошивок, инструментов и результаты каждого',
            'набора. Оригиналы старых проектов и установленный mikroPascal не изменяются.',
            'Для тестов компилятор, определения и закрытые библиотеки копируются в build/.','']
    (ROOT/'reports/COMPARISON.md').write_bytes('\n'.join(lines).encode('utf-8'))


if __name__=='__main__':main()
