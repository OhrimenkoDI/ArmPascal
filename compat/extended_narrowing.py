"""Lower checked H743 conversions from legacy binary64 to integer destinations."""

from .callback_project import Module
from .const_pointers import enum_declarations
from .ram_scopes import ScalarScopes
from .sbit_bindings import public_names
from .scoped_aliases import declared_names


DESTINATIONS = {'byte': 'Byte', 'word': 'Word', 'longint': 'LongInt'}
TYPES = {**DESTINATIONS, 'extended': 'Extended'}
PROTECTED = frozenset(TYPES).difference({'longint'}) | {'mikrocompat', 'system'}
BOUNDARIES = {';', 'begin', 'then', 'else', 'do', 'repeat', ':'}
OPERATORS = {'+', '-', '*', '/'}


def result_kind(keys, owner):
    after = owner + 1
    if keys[owner - 1] != 'function':
        return None
    if keys[after:after + 1] == ['(']:
        # Formal groups use semicolons. ScalarScopes already checked that
        # the header is balanced, including nested parentheses.
        depth = 1
        after += 1
        while after < len(keys) and depth:
            depth += (keys[after] == '(') - (keys[after] == ')')
            after += 1
    if keys[after:after + 1] == [':'] and keys[after + 2:after + 3] == [';']:
        return DESTINATIONS.get(keys[after + 1])
    return None


def fully_promoted(keys, first, end, extended):
    """Prove binary operations in evaluation order without rewriting the expression.

    The caller has validated the operand sequence and balanced parentheses.
    A literal alone does not prove a binary64 type. For example X + K * J
    can overflow before promotion, while (X + K) * J is safe to lower.
    """
    operators = []
    values = []

    def reduce_one():
        operators.pop()
        right = values.pop()
        values[-1] = values[-1] or right
        return values[-1]

    for index in range(first, end):
        key = keys[index]
        if key == '(':
            operators.append(key)
        elif key == ')':
            while operators[-1] != '(':
                if not reduce_one():
                    return False
            operators.pop()
        elif key in OPERATORS:
            if key == '/' or index == first or keys[index-1] in OPERATORS or keys[index-1] == '(':
                return False
            while operators and operators[-1] != '(' and (key != '*' or operators[-1] == '*'):
                if not reduce_one():
                    return False
            operators.append(key)
        else:
            values.append(index in extended)
    while operators:
        if not reduce_one():
            return False
    return values == [True]


def lower_extended_narrowing(tokens, path, target, project, existing_edits):
    if target != 'STM32H743VI':
        return []
    module = Module(tokens, path)
    keys = module.keys
    if 'extended' not in keys or not (DESTINATIONS.keys() | {'dword'}) & set(keys):
        return []
    declared = {keys[index] for index in declared_names(module) | enum_declarations(module)}
    if (module.name in PROTECTED or PROTECTED & declared
            or {'with', 'object', 'class'}.intersection(keys)):
        return []
    longint_shadowed = 'longint' in declared or module.name == 'longint'
    dword_shadowed = 'dword' in declared or module.name == 'dword'
    for dependency, _ in module.imports:
        owners = [owner for owner in getattr(project, 'modules', ())
                  if owner.is_unit and owner.name == dependency]
        if len(owners) != 1:
            return []
        names = public_names(owners[0])
        if PROTECTED.intersection(names):
            return []
        longint_shadowed |= 'longint' in names
        dword_shadowed |= 'dword' in names

    def unresolved(_index, reason):
        raise ValueError(reason)

    edits = []
    try:
        scopes = ScalarScopes(module, TYPES, unresolved)
    except ValueError:
        return edits

    def expression_end(first, destination, terminators):
        # Use the same lexical proof for explicit casts and assignments.
        end = first
        depth = 0
        expect_operand = True
        extended = set()
        has_longint = False
        while end < len(keys):
            key = keys[end]
            if depth == 0 and key in terminators:
                break
            if key == '(':
                if not expect_operand:
                    break
                depth += 1
            elif key == ')':
                if not depth or expect_operand:
                    return None
                depth -= 1
            elif key in OPERATORS:
                # A unary sign may follow a binary operator, as in X * -2.0.
                if expect_operand and key not in ('+', '-'):
                    return None
                expect_operand = True
            elif not expect_operand:
                return None
            elif tokens[end].kind == 'id':
                expect_operand = False
                try:
                    kind = scopes.resolve(end).kind
                except ValueError:
                    break
                if kind == 'Extended':
                    extended.add(end)
                elif kind == 'LongInt' and not longint_shadowed:
                    has_longint = True
                else:
                    break
            elif tokens[end].kind in ('number', 'real_number'):
                expect_operand = False
            else:
                return None
            end += 1
        if (depth or expect_operand or not extended or end >= len(keys)
                or keys[end] not in terminators):
            return None
        if has_longint and (destination != 'LongInt'
                            or not fully_promoted(keys, first, end, extended)):
            return None
        return end

    for index in range(2, len(keys) - 1):
        if keys[index] != ':=' or keys[index - 2] not in BOUNDARIES:
            continue
        lhs = index - 1
        try:
            if keys[lhs] == 'result' and 'result' not in declared:
                owner = scopes.owners[lhs]
                if owner not in scopes.bodies or lhs <= scopes.bodies[owner][0]:
                    continue
                destination = result_kind(keys, owner)
            else:
                destination = scopes.resolve(lhs).kind
                if destination not in DESTINATIONS.values():
                    continue
        except ValueError:
            continue
        if not destination or (destination == 'LongInt' and longint_shadowed):
            continue

        first = index + 1
        end = expression_end(first, destination, (';', 'end', 'else', 'until'))
        if end is None:
            continue
        start, stop = tokens[first].start, tokens[end - 1].end
        if any(start <= left < stop or (left < start < right) for left, right, _ in existing_edits):
            continue
        helper = 'Signed' if destination == 'LongInt' else 'Unsigned'
        edits.extend(((start, start, f'System.{destination}(MikroCompat.MikroTruncExtendedTo{helper}('),
                      (stop, stop, '))')))
    casts = {}
    if not dword_shadowed:
        casts['dword'] = 'Unsigned'
    if not longint_shadowed:
        casts['longint'] = 'Signed'
    for i in range(1, len(keys)-3):
        if keys[i] not in casts or keys[i+1] != '(' or keys[i-1] == '.':
            continue
        if keys[i] == 'longint':
            end = expression_end(i+2, 'LongInt', (')',))
            if end is None:
                continue
        else:
            # DWord conversion has only been verified for a direct identifier.
            end = i+3
            if keys[end] != ')' or tokens[i+2].kind != 'id':
                continue
            try:
                if scopes.resolve(i+2).kind != 'Extended':
                    continue
            except ValueError:
                continue
        start, stop = tokens[i].start, tokens[end].end
        if any(start <= left < stop or (left < start < right) for left, right, _ in existing_edits):
            continue
        edits.append((start, tokens[i].end, f'MikroCompat.MikroTruncExtendedTo{casts[keys[i]]}'))
    return edits
