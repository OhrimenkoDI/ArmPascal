'use strict';

const memory = [
    ['Flash used', 'flashUsed'], ['Thumb instructions', 'instructions'],
    ['Flash data and padding', 'flashDataAndPadding'],
    ['Static RAM', 'ramStatic'], ['RAM available for stack and heap', 'ramAvailable'],
    ['Flash capacity', 'flashCapacity'], ['RAM capacity', 'ramCapacity'],
];

function changes(before, after, keys) {
    return Object.fromEntries(keys.map(key => [key, (after?.[key] ?? 0) - (before?.[key] ?? 0)]));
}

function compareRows(before, after, keys) {
    const groups = new Map();
    for (const [side, rows] of [['before', before], ['after', after]]) {
        for (const row of rows) {
            if (!groups.has(row.name)) groups.set(row.name, {before: [], after: []});
            groups.get(row.name)[side].push(row);
        }
    }
    const result = [];
    function append(name, left, right, ambiguous = false) {
        const delta = changes(left, right, keys);
        const status = ambiguous ? 'unmatched'
            : !left ? 'added'
            : !right ? 'removed'
            : Object.values(delta).some(value => value !== 0) ? 'changed' : 'unchanged';
        result.push({name, before: left, after: right, delta: ambiguous ? null : delta, status});
    }
    for (const [name, group] of groups) {
        if (group.before.length <= 1 && group.after.length <= 1) {
            append(name, group.before[0] ?? null, group.after[0] ?? null);
        } else {
            // Local ELF names may repeat. Addresses can move between builds.
            for (const row of group.before) append(name, row, null, true);
            for (const row of group.after) append(name, null, row, true);
        }
    }
    return result;
}

function compareReports(before, after) {
    const sections = report => report.sections.map(({name, address, bytes, loaded, loadAddress}) =>
        ({name, address, bytes, loadAddress: loaded ? loadAddress : undefined}));
    const functions = report => report.functions.map(({name, address, bytes, instructionBytes, calls, source}) =>
        ({name, address, bytes, instructionBytes, callSites: calls.length, hasSource: Boolean(source)}));
    const metrics = memory.map(([label, key]) => ({
        label, before: before.memory[key], after: after.memory[key],
        delta: after.memory[key] - before.memory[key],
    }));
    const baselineReserved = before.memory.fixedRamReserved;
    const comparisonReserved = after.memory.fixedRamReserved;
    if (baselineReserved !== undefined || comparisonReserved !== undefined) {
        metrics.push({label:'Fixed RAM reservations', before:baselineReserved, after:comparisonReserved,
            delta:baselineReserved === undefined || comparisonReserved === undefined
                ? undefined : comparisonReserved - baselineReserved});
    }
    return {
        memory: metrics,
        sections: compareRows(sections(before), sections(after), ['bytes']),
        functions: compareRows(functions(before), functions(after), ['bytes', 'instructionBytes', 'callSites']),
    };
}

module.exports = {compareReports};
