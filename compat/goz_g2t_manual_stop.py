"""Recognize the archived GOZ-G2T manual emergency-stop bit forms."""

from .absolute_ram import WINDOW_START


MANUAL_STOP = 'msmanemerstop'
TRACK_ASSIGNMENTS = (
    'with trst do begin pt_x := intpxg + intpsmx ; pt_y := intpyg + intpsmx ; '
    'pt_cosfi := intpcosfi ; pt_sinfi := intpsinfi ; end'
).split()


def verified_manual_stop(consumer, bindings, owners, with_scopes):
    if consumer.name != 'utranslate' or not consumer.is_unit:
        return frozenset()
    if len(with_scopes) != 2 or any(consumer.keys[start:end+1] != TRACK_ASSIGNMENTS
                                    for start, end in with_scopes):
        return frozenset()
    owner = owners.get(MANUAL_STOP)
    binding = bindings.get(MANUAL_STOP)
    if owner is None or owner.name != 'uperf' or binding is None:
        return frozenset()
    if (binding.register, binding.address, binding.ram_width, binding.bit, binding.ram_symbol) != (
            'MAINSTATUS', WINDOW_START, 32, 0, None):
        return frozenset()
    start, end = binding.declaration_start, binding.declaration_end
    if owner.keys[start:end+1] != [MANUAL_STOP, ':', 'sbit', 'at', 'mainstatus', '.', '0', ';']:
        return frozenset()
    occurrences = [i for i, key in enumerate(consumer.keys) if key == MANUAL_STOP]
    if len(occurrences) != 3:
        return frozenset()
    set_at, read_at, clear_at = occurrences
    set_form = f'then begin {MANUAL_STOP} := 1 ; exit ; end ;'.split()
    reset_form = f'then begin if {MANUAL_STOP} = 1 then begin {MANUAL_STOP} := 0 ;'.split()
    if (set_at < 2 or consumer.keys[set_at-2:set_at-2+len(set_form)] != set_form
            or read_at < 3 or consumer.keys[read_at-3:read_at-3+len(reset_form)] != reset_form
            or clear_at != read_at+5):
        return frozenset()
    return frozenset((MANUAL_STOP,))
