"""Lower proven binary64 conversions on H743VI and F401CC/RC/RE."""

from .callback_project import Module
from .const_pointers import enum_declarations
from .fixed_string_results import value_parameters
from .ram_scopes import ScalarScopes
from .sbit_calls import argument_spans
from .sbit_bindings import public_names
from .scoped_aliases import declared_names


F401_TARGETS = frozenset(('STM32F401CC', 'STM32F401RC', 'STM32F401RE'))
DESTINATIONS = {'byte': 'Byte', 'word': 'Word', 'longint': 'LongInt'}
TYPES = {**DESTINATIONS, 'extended': 'Extended'}
PROTECTED = frozenset(TYPES).difference({'longint'}) | {'mikrocompat', 'system'}
BOUNDARIES = {';', 'begin', 'then', 'else', 'do', 'repeat', ':'}
OPERATORS = {'+', '-', '*', '/'}


def result_kind(keys, owner, destinations):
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
        return destinations.get(keys[after + 1])
    return None


def fully_promoted(keys, first, end, extended, call=None):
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
        # The call's arguments were proved independently. Its name is the
        # only operand in the outer expression, regardless of argument count.
        if call and call[0] < index < call[1]:
            continue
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


def local_value_calls(module, scopes, conflicts):
    """Only unqualified calls to an earlier, uniquely defined local routine."""
    keys = module.keys
    if 'overload' in keys or 'label' in keys:
        return

    def signature(index):
        if keys[index-1] not in ('function', 'procedure') or keys[index+1] != '(':
            return None
        params, closing = value_parameters(module.tokens, keys, index+1)
        if not params:
            return None
        # Reject modifiers, references, defaults and complex result types.
        if keys[index-1] == 'procedure' and keys[closing+1] == ';':
            return params, None
        if (keys[index-1] == 'function' and keys[closing+1:closing+2] == [':']
                and keys[closing+3:closing+4] == [';']):
            return params, keys[closing+2]
        return None

    known = {}
    for routine, (_, end) in scopes.bodies.items():
        name = keys[routine]
        if name in conflicts:
            continue
        shape = signature(routine)
        if shape is None:
            continue
        declarations = [b.declaration for b in scopes.names.get(name, ()) if not b.scope]
        if declarations != [routine]:
            # A unit may have a matching interface declaration.
            if (len(declarations) != 2 or declarations[1] != routine
                    or not module.public(declarations[0]) or signature(declarations[0]) != shape):
                continue
        if 'longint' in shape[0] or shape[1] == 'extended':
            known[name] = end, shape

    for call in range(1, len(keys)-1):
        name = keys[call]
        if name not in known or keys[call+1] != '(' or keys[call-1] in ('.', '@'):
            continue
        end, (params, result) = known[name]
        owner = scopes.owners[call]
        if call <= end or (owner and any(b.scope == owner for b in scopes.names[name])):
            continue
        spans = argument_spans(keys, call+1)
        if len(spans) == len(params):
            yield call, params, result, spans


def signed_contexts(module, scopes, conflicts, extended_actual, address_scopes):
    """Resolve a single chain of Extended calls, from innermost to outermost."""
    calls = list(local_value_calls(module, scopes, conflicts))
    arguments = [span for _, params, _, spans in calls
                 for kind, span in zip(params, spans) if kind == 'longint']
    returns = {}
    # A nested call follows its parent in token order. No recursive parsing
    # or rewriting is needed, and only the final signed conversion is emitted.
    for call, params, result, spans in reversed(calls):
        if result != 'extended':
            continue
        nested = [first for first, end in spans if returns.get(first) == end]
        if len(nested) > 1:
            continue  # Evaluation order of two independent calls is unproven.
        try:
            for kind, (first, end) in zip(params, spans):
                if kind == 'extended' and first in nested:
                    continue
                if kind == 'extended' and not nested:
                    if not extended_actual(first, end):
                        break
                    continue
                if (kind not in ('longint', 'extended') or end != first+1
                        or module.tokens[first].kind != 'id'):
                    break
                binding = scopes.resolve(first)
                if binding.kind != TYPES[kind]:
                    break
                # A nested call must not change another actual while the
                # parent evaluates its argument list.
                if nested and (binding.storage not in ('local', 'value-parameter')
                               or binding.scope in address_scopes):
                    break
            else:
                returns[call] = spans[-1][1]+1
        except ValueError:
            continue
    return arguments, returns


def lower_extended_narrowing(tokens, path, target, project, existing_edits):
    f401 = target in F401_TARGETS
    if not f401 and target != 'STM32H743VI':
        return []
    module = Module(tokens, path)
    keys = module.keys
    if 'extended' not in keys or not (DESTINATIONS.keys() | {'dword'}) & set(keys):
        return []
    enum_names = {keys[index] for index in enum_declarations(module)}
    declared = {keys[index] for index in declared_names(module)} | enum_names
    conflicts = enum_names | {module.name}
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
        conflicts.update(names)
        if PROTECTED.intersection(names):
            return []
        longint_shadowed |= 'longint' in names
        dword_shadowed |= 'dword' in names

    # Only the tested F401s have implicit DWord assignment/return probes.
    # Resolve
    # a shadowed DWord independently of Byte, Word and LongInt.
    destinations = DESTINATIONS
    if f401 and not dword_shadowed:
        destinations = {**DESTINATIONS, 'dword': 'DWord'}

    def unresolved(_index, reason):
        raise ValueError(reason)

    edits = []
    try:
        operands = {**TYPES, **destinations}
        if not f401 and not dword_shadowed:
            operands['dword'] = 'DWord'
        scopes = ScalarScopes(module, operands, unresolved)
    except ValueError:
        return edits

    address_scopes = {scopes.owners[i] for i, key in enumerate(keys) if key in ('@', 'absolute')}

    def expression_end(first, destination, terminators):
        # Use the same lexical proof for explicit casts and assignments.
        end = first
        depth = 0
        expect_operand = True
        extended = set()
        has_longint = False
        unsigned_scale = False
        call = None
        shared_operand = False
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
                if destination == 'LongInt' and end in returns:
                    if call is not None:
                        return None
                    call = end, returns[end]
                    extended.add(end)
                    end = returns[end]
                    continue
                try:
                    binding = scopes.resolve(end)
                except ValueError:
                    break
                shared_operand |= (binding.storage not in ('local', 'value-parameter')
                                   or binding.scope in address_scopes)
                kind = binding.kind
                if kind == 'Extended':
                    extended.add(end)
                elif kind == 'LongInt' and not longint_shadowed:
                    has_longint = True
                elif (kind == 'DWord' and not f401 and not dword_shadowed
                      and destination == 'LongInt' and end >= first+2
                      and keys[end-1] == '*' and end-2 in extended):
                    # Only a direct unsigned multiplier of a binary64 scalar.
                    # Never reinterpret a precomputed integer subexpression.
                    unsigned_scale = True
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
        if call and shared_operand:
            # A global, VAR or address-exposed operand may change during the call.
            return None
        if unsigned_scale and call:
            return None
        if has_longint or unsigned_scale or destination == 'Extended' or call:
            if destination not in ('LongInt', 'Extended') or not fully_promoted(keys, first, end, extended, call):
                return None
        return end

    def extended_actual(first, end):
        # Prove arithmetic inside the argument before considering the outer call.
        # This pass never considers calls itself or produces edits.
        return expression_end(first, 'Extended', (',', ')')) == end

    arguments, returns = (), {}
    if not longint_shadowed and 'longint' in keys:
        arguments, returns = signed_contexts(module, scopes, conflicts, extended_actual, address_scopes)

    for index in range(2, len(keys) - 1):
        if keys[index] != ':=' or keys[index - 2] not in BOUNDARIES:
            continue
        lhs = index - 1
        try:
            if keys[lhs] == 'result' and 'result' not in declared:
                owner = scopes.owners[lhs]
                if owner not in scopes.bodies or lhs <= scopes.bodies[owner][0]:
                    continue
                destination = result_kind(keys, owner, destinations)
            else:
                destination = scopes.resolve(lhs).kind
                if destination not in destinations.values():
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
    for first, end in arguments:
        if expression_end(first, 'LongInt', (',', ')')) != end:
            continue
        start, stop = tokens[first].start, tokens[end-1].end
        if any(start <= left < stop or (left < start < right) for left, right, _ in existing_edits):
            continue
        edits.extend(((start, start, 'MikroCompat.MikroTruncExtendedToSigned('),
                      (stop, stop, ')')))

    casts = {}
    if f401:
        casts.update(byte='Unsigned', word='Unsigned')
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
            # Only direct identifiers have a proven unsigned cast policy.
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
        conversion = f'MikroCompat.MikroTruncExtendedTo{casts[keys[i]]}'
        # Preserve the cast width even when its surrounding expression
        # consumes a wider value (for example a DWord array element).
        if keys[i] in ('byte', 'word'):
            conversion = 'System.' + destinations[keys[i]] + '(' + conversion
            edits.append((stop, stop, ')'))
        edits.append((start, tokens[i].end, conversion))
    return edits
