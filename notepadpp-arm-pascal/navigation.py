"""Resolve source declarations within Pascal scopes and direct imports."""
from bisect import bisect_right
from dataclasses import dataclass, field

from project import load, output_dir
from compat.frontend import tokenize
from compat.project import build_inputs


SUFFIXES = ('.pas', '.pp', '.mpas', '.lpr')
ROUTINES = {'procedure', 'function', 'constructor', 'destructor', 'operator'}
SECTIONS = {'var', 'threadvar', 'const', 'resourcestring', 'type', 'label'}
CODE_START = {'begin', 'asm', 'implementation', 'initialization', 'finalization', 'end'}
DECLARATION_START = SECTIONS | ROUTINES | CODE_START | {'uses'}
MODIFIERS = {'assembler', 'cdecl', 'cppdecl', 'deprecated', 'experimental', 'export',
             'external', 'far', 'forward', 'inline', 'interrupt', 'local', 'nostackframe',
             'overload', 'pascal', 'platform', 'public', 'register', 'safecall', 'softfloat',
             'stdcall', 'varargs', 'vectorcall', 'weakexternal'}


@dataclass
class Scope:
    declarations: dict = field(default_factory=dict)
    children: list = field(default_factory=list)
    start: int = 0
    stop: int = 0

    def add(self, name, index):
        self.declarations.setdefault(name, []).append(index)


@dataclass(frozen=True)
class Import:
    name: str
    first: int
    stop: int
    filename: str | None


class Module:
    def __init__(self, path, source=None):
        self.path = path
        if source is None:
            data = path.read_bytes()
            try:
                source = data.decode('utf-8-sig')
            except UnicodeDecodeError:
                source = data.decode('cp1251', errors='replace')
        self.tokens = [token for token in tokenize(source, path)
                       if token.kind not in ('comment', 'space', 'directive')]
        self.keys = [token.text.casefold() for token in self.tokens] + ['']
        self.globals = Scope()
        self.exports = Scope()
        self.imports = []
        self.bodies = set()
        self.name = ''
        self.header = 0
        self.boundary = len(self.tokens)
        self.pos = 0
        if self.keys[0] in ('unit', 'program', 'library') and len(self.tokens) > 1:
            self.name, _ = self.qualified_name(1)
            self.header = 1
            self.pos = self.statement_end(1) + 1
        if self.keys[0] == 'unit':
            if self.key() == 'interface':
                self.pos += 1
            self.declarations(self.exports, prototypes=True)
            self.boundary = self.pos
            if self.key() == 'implementation':
                self.pos += 1
        self.declarations(self.globals)

    def key(self):
        return self.keys[min(self.pos, len(self.tokens))]

    def qualified_name(self, start):
        end = start
        while end + 2 < len(self.tokens) and self.keys[end+1] == '.' and self.tokens[end+2].kind == 'id':
            end += 2
        return ''.join(self.keys[start:end+1]), end

    def statement_end(self, start):
        depth = 0
        for i in range(start, len(self.tokens)):
            word = self.keys[i]
            if word in ('(', '[', 'record', 'object'):
                depth += 1
            elif word == 'class' and self.keys[i-1] == '=' and self.keys[i+1] not in ('of', ';'):
                depth += 1
            elif word in (')', ']', 'end') and depth:
                depth -= 1
            elif word == ';' and depth == 0:
                return i
        return len(self.tokens)

    def declarations(self, scope, prototypes=False):
        while (word := self.key()) and word not in CODE_START:
            if word == 'uses':
                self.read_imports()
            elif word in SECTIONS:
                self.pos += 1
                while self.key() and self.key() not in DECLARATION_START:
                    end = self.statement_end(self.pos)
                    if word != 'label':
                        delimiters = (':',) if word in ('var', 'threadvar') else (':', '=')
                        self.read_names(scope, self.pos, end, delimiters)
                    self.pos = end + 1
            elif word in ROUTINES:
                self.read_routine(scope, prototypes)
            else:
                self.pos += 1

    def read_names(self, scope, start, stop, delimiters):
        i = start
        positions = []
        while i < stop and self.tokens[i].kind == 'id':
            positions.append(i)
            i += 1
            if self.keys[i] != ',':
                break
            i += 1
        if i < stop and self.keys[i] in delimiters:
            for index in positions:
                scope.add(self.keys[index], index)

    def read_imports(self):
        end = self.statement_end(self.pos + 1)
        i = self.pos + 1
        while i < end and self.tokens[i].kind == 'id':
            first = i
            name, last = self.qualified_name(i)
            i = last + 1
            filename = None
            if i + 1 < end and self.keys[i] == 'in' and self.tokens[i+1].kind == 'literal':
                filename = self.tokens[i+1].text[1:-1].replace("''", "'")
                i += 2
            self.imports.append(Import(name, first, i, filename))
            if self.keys[i] != ',':
                break
            i += 1
        self.pos = end + 1

    def read_routine(self, parent, prototype):
        index = self.pos + 1
        end = self.statement_end(index)
        self.pos = end + 1
        if index >= end or self.tokens[index].kind != 'id':
            return
        name, last = self.qualified_name(index)
        parent.add(name, last)
        terminal = False
        while self.key() in MODIFIERS:
            terminal |= self.key() in ('external', 'forward', 'weakexternal')
            self.pos = self.statement_end(self.pos) + 1
        if prototype or terminal:
            return
        scope = Scope(start=last+1)
        if self.keys[last+1] == '(':
            i = last + 2
            while i < end and self.keys[i] != ')':
                while self.keys[i] in ('const', 'constref', 'var', 'out'):
                    i += 1
                stop = self.parameter_end(i, end)
                self.read_names(scope, i, stop, (':',))
                i = stop + 1 if self.keys[stop] == ';' else stop
        self.declarations(scope)
        if self.key() in ('begin', 'asm'):
            self.read_body()
            scope.stop = self.pos
            parent.children.append(scope)
            self.bodies.add(last)

    def parameter_end(self, start, stop):
        depth = 0
        for i in range(start, stop):
            word = self.keys[i]
            if depth == 0 and word in (')', ';'):
                return i
            if word in ('(', '['):
                depth += 1
            elif word in (')', ']'):
                depth -= 1
        return stop

    def read_body(self):
        depth = 1
        self.pos += 1
        while self.key() and depth:
            word = self.key()
            if word in ('begin', 'case', 'try', 'asm'):
                depth += 1
            elif word == 'end':
                depth -= 1
            self.pos += 1
        if self.key() == ';':
            self.pos += 1

    def at(self, line, column):
        starts = [(token.line, token.column) for token in self.tokens]
        index = bisect_right(starts, (line, column)) - 1
        if index >= 0:
            token = self.tokens[index]
            if token.line == line and column <= token.column + len(token.text):
                return index
        return None

    def scopes(self, index):
        if self.keys[0] == 'unit' and index < self.boundary:
            return [self.exports]
        scope = self.globals
        scopes = [self.exports, scope]
        while child := next((item for item in scope.children if item.start <= index < item.stop), None):
            scopes.append(child)
            scope = child
        return reversed(scopes)

    def location(self, index):
        if not self.tokens:
            return self.path, 1, 1
        token = self.tokens[min(index, len(self.tokens)-1)]
        return self.path, token.line, token.column

    def definitions(self, indices):
        bodies = [index for index in indices if index in self.bodies]
        return [self.location(index) for index in (bodies or indices)]


class Navigator:
    def __init__(self, project=None):
        self.folders = []
        self.explicit = []
        self.cache = {}
        if not project:
            return
        config = load(project)
        root = project.parent
        source = (root/config['source']).resolve()
        self.folders.extend((source.parent, root))
        self.folders.extend((root/path).resolve() for path in config.get('unitPaths', []))
        for path in config.get('units', []):
            unit = (root/path).resolve()
            self.explicit.append(unit)
            self.folders.append(unit.parent)
        if source.suffix.lower() == '.mppar':
            inputs, _, folders, _ = build_inputs(source, include_dirs=[(root/path).resolve() for path in config.get('includeDirs', [])])
            self.explicit.extend(inputs[1:])
            self.folders.extend(folders)
        if 'miniH743' in config:
            from mini_h743 import EXAMPLES, LCD_PROJECT, UNIT_PATHS
            if project.parent.name == '07-ADC_Test':
                self.folders.append(EXAMPLES/LCD_PROJECT/'arm-pascal')
            if project.parent.name == '11-ExtMem_Boot_USB':
                self.folders.append(EXAMPLES/'02-ExtMem_Boot'/'arm-pascal')
            self.folders.extend(UNIT_PATHS)
            for profile in (config.get('profile', 'debug'), 'release', 'debug'):
                self.folders.append(output_dir(project, config, profile))

    def module(self, path):
        if path not in self.cache:
            self.cache[path] = Module(path)
        return self.cache[path]

    def imported(self, module, dependency):
        if dependency.filename:
            path = (module.path.parent/dependency.filename).resolve()
            return self.module(path) if path.is_file() else None
        for directory in dict.fromkeys((module.path.parent, *self.folders)):
            for suffix in SUFFIXES:
                path = directory/(dependency.name + suffix)
                if path.is_file():
                    candidate = self.module(path.resolve())
                    if candidate.name == dependency.name:
                        return candidate
        for path in self.explicit:
            if path.is_file():
                candidate = self.module(path)
                if candidate.name == dependency.name:
                    return candidate
        return None

    def find(self, path, line, column, snapshot=None):
        module = Module(path, snapshot) if snapshot is not None else self.module(path)
        index = module.at(line, column)
        if index is None:
            return '', []
        name = module.keys[index]
        for dependency in module.imports:
            if dependency.first <= index < dependency.stop:
                target = self.imported(module, dependency)
                return dependency.name, [target.location(target.header)] if target else []
        if module.tokens[index].kind != 'id':
            return '', []
        imports = [dep for dep in module.imports if dep.first < module.boundary or index > module.boundary]
        start = index
        while start >= 2 and module.keys[start-1] == '.' and module.tokens[start-2].kind == 'id':
            start -= 2
        qualifier = ''.join(module.keys[start:index-1]) if start != index else ''
        if qualifier and qualifier != module.name:
            imports = [dep for dep in imports if dep.name == qualifier]
        else:
            for scope in module.scopes(index):
                if candidates := scope.declarations.get(name):
                    return name, module.definitions(candidates)
            if qualifier:
                return name, []
        for dependency in reversed(imports):
            target = self.imported(module, dependency)
            if target and (exported := target.exports.declarations.get(name)):
                implementations = [i for i in target.globals.declarations.get(name, []) if i in target.bodies]
                if len(exported) > 1 and len(implementations) != len(exported):
                    return name, target.definitions(exported)
                return name, target.definitions([*exported, *implementations])
        return name, []
