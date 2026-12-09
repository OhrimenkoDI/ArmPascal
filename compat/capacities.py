"""Bounded local constant expressions used only for legacy string capacities.

No general Pascal constant folding: each term/intermediate must be 0..65534,
and only +, -, parentheses and local untyped integer constants are accepted.
Names that also declare another kind of symbol fail closed across all scopes.
"""


class CapacityConstants:
    def __init__(self, tokens, *, imported=()):
        self.tokens = tokens
        self.imported = dict(imported)
        self.keys = [t.text.lower() for t in tokens]
        self.definitions = {}
        self.constant_names = set()
        self.shadowed = set()
        self.cache = {}
        module_declarations = True
        interface_end = (self.keys.index('implementation')
                         if self.keys[:1] == ['unit'] and 'implementation' in self.keys else 0)
        parentheses = 0
        for i, key in enumerate(self.keys):
            if key == 'implementation':
                module_declarations = True
            elif key in ('procedure', 'function', 'begin') and i >= interface_end:
                module_declarations = False
            elif key == '(':
                parentheses += 1
            elif key == ')':
                parentheses = max(0, parentheses-1)
            if key != 'const' or parentheses:
                continue
            j = i+1
            while j+1 < len(tokens) and tokens[j].kind == 'id' and self.keys[j+1] in ('=', ':'):
                end = next((k for k in range(j+2,len(tokens)) if self.keys[k] == ';'), len(tokens))
                expression = (j+2,end) if self.keys[j+1] == '=' and module_declarations else None
                self.definitions.setdefault(self.keys[j], []).append((j, expression))
                self.constant_names.add(j)
                j = end+1
        for i, key in enumerate(self.keys):
            if key in ('procedure','function') and i+1 < len(tokens):
                self.shadowed.add(self.keys[i+1])
            elif key == ':':
                j = i-1
                while j >= 0 and tokens[j].kind == 'id':
                    if j not in self.constant_names: self.shadowed.add(self.keys[j])
                    if j < 2 or self.keys[j-1] != ',': break
                    j -= 2
            elif key == '=' and i and tokens[i-1].kind == 'id' and i-1 not in self.constant_names:
                # This also conservatively rejects an equality expression using
                # the same name; no scope is guessed from a partial parse.
                self.shadowed.add(self.keys[i-1])

    def name_value(self, name, chain, use_position):
        if name in self.shadowed: raise ValueError('capacity name is shadowed or ambiguous')
        if name not in self.definitions:
            if name in self.imported:
                return self.imported[name]
            raise ValueError('capacity constant is not declared locally')
        if name in chain: raise ValueError('cyclic capacity constants')
        if len(chain) >= 32: raise ValueError('capacity constant chain exceeds 32 names')
        if any(index >= use_position for index,expression in self.definitions[name]):
            raise ValueError('capacity constant must precede its use')
        if name in self.cache: return self.cache[name]
        values = set()
        for index, expression in self.definitions[name]:
            if expression is None: raise ValueError('typed or non-module capacity constants are unverified')
            values.add(self.expression(*expression, chain=chain+(name,)))
        if len(values) != 1: raise ValueError('capacity constant has conflicting declarations')
        value = values.pop()
        self.cache[name] = value
        return value

    def expression(self, start, end, *, chain=()):
        if end-start > 128: raise ValueError('capacity expression exceeds 128 tokens')
        position = start
        def bounded(value):
            if not 0 <= value <= 65534: raise ValueError('capacity term/intermediate is outside 0..65534')
            return value
        def term(depth):
            nonlocal position
            if depth > 16: raise ValueError('capacity expression exceeds 16 parentheses')
            if position >= end: raise ValueError('incomplete capacity expression')
            token = self.tokens[position]
            key = self.keys[position]
            position += 1
            if key == '(':
                value = addition(depth+1)
                if position >= end or self.keys[position] != ')': raise ValueError('unclosed capacity parentheses')
                position += 1
                return value
            if token.kind == 'number': return bounded(int(key))
            if token.kind == 'hex': return bounded(int(key[1:] if key.startswith('$') else key[2:],16))
            if token.kind == 'id': return bounded(self.name_value(key, chain, position-1))
            raise ValueError('capacity expressions support only integer constants, +, - and parentheses')
        def addition(depth):
            nonlocal position
            value = term(depth)
            while position < end and self.keys[position] in ('+','-'):
                operator = self.keys[position]
                position += 1
                other = term(depth)
                value = bounded(value+other if operator == '+' else value-other)
            return value
        value = addition(0)
        if position != end: raise ValueError('capacity expressions support only +, - and parentheses')
        return value

    def string_capacity(self, string_index):
        if string_index+1 >= len(self.tokens) or self.keys[string_index+1] != '[':
            raise ValueError('string storage requires an explicit capacity')
        end = next((j for j in range(string_index+2,len(self.tokens)) if self.keys[j] in (']',';')), len(self.tokens))
        if end == len(self.tokens) or self.keys[end] != ']': raise ValueError('unclosed string capacity')
        capacity = self.expression(string_index+2,end)
        if capacity == 0: raise ValueError('string capacity must be 1..65534')
        return capacity, end
