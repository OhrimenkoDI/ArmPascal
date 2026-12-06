"""Render measured comparisons, explicitly separating probes from full projects."""
import datetime
import json
from pathlib import Path
import subprocess

ROOT=Path(__file__).resolve().parents[1]


def main():
    def read(name):
        value=json.loads((ROOT/'reports'/name).read_text(encoding='utf-8'))
        if value['status']!='passed':raise ValueError(name+' has not passed')
        return value
    target=read('target-comparison.json')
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
           '- mikroPascal: локальная копия установленного компилятора, -RA -MSF -DBG -LHF -BIN -fo16, определения и библиотеки соответствующего CPU.',
           '- Flash — длина BIN с векторами, константами, startup, RTL и выравниванием, без DWARF. RAM — статический отчёт MikroE / выделенная область .data+.bss FPC; стек приведён отдельно.',
           '- Число инструкций и обращений к данным измерено эмулятором. Время, такты, Flash wait states, кэши, DMA и периферия не измерены.',
           '- Для M7 распределение RAM отличается: MikroE использует свои определения, ARM Pascal — SRAM1/2 F767 или AXI SRAM H743. Поэтому аппаратное ускорение из этих чисел вывести нельзя.',
           '- Подсчёт начинается на входе в процедуру и заканчивается перед возвратом в вызывающий код. Вложенные вызовы включены; startup и вызывающая инструкция BL исключены.','',
           'Компилятор ARM Pascal SHA-256: `'+target['fpcSha256']+'`.',
           'Эмулятор: официальный Unicorn `'+target['emulator']['upstreamRevision']+'`,',
           'исправление обработки Thumb IT с memory hooks; SHA DLL: `'+target['emulator']['dllSha256']+'`.','',
           '## Размер и статическая память одинаковой вычислительной программы','',
           'Все числа в байтах; изменение Flash — Release относительно mikroPascal.','',
           '| CPU | Mikro Flash | Debug Flash | Release Flash | Изменение | Mikro RAM | Release RAM |',
           '|---|---:|---:|---:|---:|---:|---:|']
    for name,row in target['targets'].items():
        m,d,r=[row['builds'][p] for p in ['mikroPascal','debug','release']]
        lines.append(f"| {name} | {m['flashBinBytes']} | {d['flashBinBytes']} | {r['flashBinBytes']} | {delta(m['flashBinBytes'],r['flashBinBytes'])} | {m['staticRamBytes']} | {r['staticRamBytes']} |")
    lines+=['','## Выполненные инструкции — не время на плате','',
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
            '## Дополнительные пробы размера на G030','',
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
            '- Полные проекты блокируют строки в сложных структурах, sbit/volatile/размещение, обработчики прерываний и библиотеки. Условные директивы, PLD и include числовых констант уже проверены. Для восьми прямых include созданы отдельные копии внешних файлов; прочие зависимости ещё не полностью разрешены.',
            '- Эти тесты не прошивают платы. Аппаратные измерения для новых CPU не проводились; периферия и механика не проверены.',
            '- Состояние каждой исходной конфигурации и диагностика находятся в corpus-matrix.json. Прохождение отдельных модулей адаптером не означает успешной сборки проекта.','',
            '| Проект / конфигурация | CPU | Модули приняты / проверены | Полная сборка |',
            '|---|---|---:|---|']
    for project in corpus['projects']:
        for config in project['configurations']:
            lines.append(f"| {project['id']} / {config['project']} | {config['target']} | {config['frontendAccepted']} / {config['sourceModules']} | Не достигнута |")
    lines+=['','## Воспроизведение и исходные данные','',
            '```bat',
            'python tools\\build_test_emulator.py',
            'python tests\\run_targets.py',
            'python tests\\compare_targets.py',
            'python tests\\compare_sizes.py',
            'python tests\\compare_speed.py',
            'python tools\\render_comparison.py',
            '```','',
            '- [Все CPU, размеры и вычислительные измерения](target-comparison.json)',
            '- [Проверка ядра и Object Pascal](target-tests.json)',
            '- [Размеры G030](code-size-comparison.json)',
            '- [Вычислительные измерения G030](code-speed-comparison.json)',
            '- [Матрица старых проектов](corpus-matrix.json)',
            '- [Параметры CPU и источники](../docs/CPU_TARGETS.md)','',
            'JSON содержит SHA исходников, прошивок, инструментов и результаты каждого',
            'набора. Оригиналы старых проектов и установленный mikroPascal не изменяются.',
            'Для тестов компилятор, определения и закрытые библиотеки копируются в build/.','']
    (ROOT/'reports/COMPARISON.md').write_text('\n'.join(lines),encoding='utf-8')


if __name__=='__main__':main()
