"""Lower the bounded whole-word read forms used by F401 serial receive code."""

READS = {
    'usart1_sr': 'APCReadUSART1Status',
    'usart1_dr': 'APCReadUSART1Data',
    'dma2_s5ndtr': 'APCReadDMA2Stream5Count',
}
OWNED = set(READS) | {helper.lower() for helper in READS.values()}


def lower_serial_reads(tokens, path, libraries, bit_starts):
    if 'serial-reads-f401' not in libraries:
        return []
    from .frontend import CompatibilityError

    keys = [t.text.lower() for t in tokens]
    edits = []
    for i, key in enumerate(keys):
        if key not in READS or tokens[i].start in bit_starts:
            continue
        def fail(reason):
            raise CompatibilityError(path, tokens[i], 'MP029', reason)

        previous = keys[i-1] if i else ''
        after = keys[i+1:i+2]
        if previous == '@':
            fail('Serial register address binding requires a separate DMA policy')
        if after == [':=']:
            fail('Whole serial register writes require a separate register policy')

        assignment = i-1
        if key == 'dma2_s5ndtr' and previous == '-' and i >= 3:
            limit = tokens[i-2]
            if limit.kind in {'id', 'number', 'hex'} and keys[i-2] not in READS:
                assignment = i-3
        destination = assignment-1
        if (destination < 0 or tokens[destination].kind != 'id' or keys[assignment] != ':='
                or (destination > 0 and keys[destination-1] in {'.', '^', '@'})
                or not after or after[0] not in {';', 'end', 'else', 'until'}):
            fail('Expected a direct whole-register read into a named variable or a scalar minus DMA2_S5NDTR')
        token = tokens[i]
        edits.append((token.start, token.end, READS[key]+'()'))
    return edits
