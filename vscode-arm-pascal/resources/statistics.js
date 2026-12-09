'use strict';
const vscode = acquireVsCodeApi();
const main = document.querySelector('#content');
const navigation = document.querySelector('#sections');
const tabs = [
    ['summary','Summary'],['functions','Functions'],['variables','RAM variables'],['locals','Locals'],
    ['constants','Flash constants'],['registers','SFR'],['calls','Call tree']
];
const compareTabs = [['summary','Summary'],['sections','Sections'],['functions','Functions']];
let report, comparison, active = 'summary', query = '', sortKey = 'address', ascending = true;
let showUnchanged = false;
let functions = new Map(), selectedFunction;
const number = new Intl.NumberFormat();
const hex = value => '0x'+value.toString(16).toUpperCase().padStart(8,'0');

function node(tag, value) {
    const result = document.createElement(tag);
    if (value !== undefined) result.textContent = value;
    return result;
}

function label(row) {
    const parts = row.name.split('_$$_');
    if (parts.length !== 2) return row.name;
    const scope = parts[0].replace(/^TC_\$|^U_\$|^P\$/,'');
    return scope+'.'+parts[1].split('$')[0];
}

function tableHeader(table, names) {
    const header = node('thead');
    const row = node('tr');
    for (const name of names) {
        const item = node('th');
        item.scope = 'col';
        item.append(name);
        row.append(item);
    }
    header.append(row);
    table.append(header);
}

function optimizationFlags(flags) {
    const line = node('p');
    const recorded = Array.isArray(flags) && flags.length && flags.every(flag => typeof flag === 'string' && flag.length);
    line.append('Optimization flags · ', recorded ? node('code',flags.join(' ')) : 'Not recorded');
    return line;
}

function summary() {
    const data = report.memory;
    const layout = node('div');
    layout.className = 'memory';
    for (const [title, used, maximum, note] of [
        ['Flash',data.flashUsed,data.flashCapacity,number.format(data.instructions)+' bytes of instructions'],
        ['RAM',data.ramStatic,data.ramCapacity,number.format(data.ramAvailable)+' bytes available for stack and heap']
    ]) {
        const card = node('section');
        const meter = node('meter');
        meter.max = maximum;
        meter.value = used;
        meter.setAttribute('aria-label',title+' used');
        const metric = number.format(used)+' / '+number.format(maximum)+' B В· '+(used/maximum*100).toFixed(1)+'%';
        card.append(node('h2',title),node('p',metric),meter,node('p',note));
        layout.append(card);
    }
    main.append(optimizationFlags(report.optimizationFlags),layout);
    const reservations = data.fixedRamReservations ?? [];
    if (reservations.length) {
        main.append(node('h2','Fixed RAM reservations'));
        const table = node('table');
        tableHeader(table,['Region','Address','Bytes']);
        const body = node('tbody');
        for (const {name, address, bytes} of reservations) {
            const row = node('tr');
            row.append(node('td',name),node('td',hex(address)),node('td',number.format(bytes)));
            body.append(row);
        }
        table.append(body);
        main.append(table,node('p',number.format(data.fixedRamReserved)+' bytes reserved'));
    }
    if (data.fixedDTCMRecord && (!reservations.length || data.fixedDTCMStorage)) {
        const {address, bytes} = data.fixedDTCMRecord;
        main.append(node('p','Fixed DTCM record · '+number.format(bytes)+' bytes at '+hex(address)));
    }
    main.append(node('h2','Sections'));
    const table = node('table');
    tableHeader(table,['Section','Address','Size','Load address']);
    const body = node('tbody');
    for (const section of report.sections) {
        const row = node('tr');
        for (const value of [section.name,hex(section.address),number.format(section.bytes),
            section.loaded ? hex(section.loadAddress) : 'вЂ”']) row.append(node('td',value));
        body.append(row);
    }
    table.append(body);
    main.append(table);
}

function viewTable() {
    const controls = node('div');
    controls.className = 'filters';
    const search = node('input');
    search.type = 'search';
    search.placeholder = 'Filter by name or address';
    search.setAttribute('aria-label',search.placeholder);
    search.value = query;
    const count = node('span');
    controls.append(search,count);
    const table = node('table');
    const columns = [['Name','name'],['Address','address'],['Bytes','bytes']];
    if (active === 'functions') columns.push(['Instructions','instructionBytes']);
    const buttons = columns.map(([caption,key]) => {
        const item = node('button');
        item.addEventListener('click',() => {
            ascending = sortKey === key ? !ascending : key !== 'bytes' && key !== 'instructionBytes';
            sortKey = key;
            update();
        });
        return [item,caption,key];
    });
    tableHeader(table,buttons.map(([button]) => button));
    const rows = node('tbody');
    table.append(rows);
    main.append(controls,table);
    if (active === 'variables') main.append(node('p','Linked RAM symbols'));
    if (active === 'registers') main.append(node('p','Target register catalog'));
    const source = report[active];
    const max = Math.max(1,...source.map(row => row.bytes));
    function update() {
        const filter = query.trim().toLowerCase();
        const visible = source.filter(row => [label(row),row.name,hex(row.address)].some(v => v.toLowerCase().includes(filter)));
        visible.sort((a,b) => {
            const delta = sortKey === 'name' ? label(a).localeCompare(label(b)) : a[sortKey]-b[sortKey];
            return (ascending ? delta : -delta) || a.address-b.address;
        });
        count.textContent = visible.length+' / '+source.length;
        for (const [button,caption,key] of buttons) {
            button.textContent = caption+(key === sortKey ? ascending ? ' в†‘' : ' в†“' : '');
            button.parentElement.setAttribute('aria-sort',key === sortKey ? ascending ? 'ascending' : 'descending' : 'none');
        }
        rows.replaceChildren();
        for (const item of visible) {
            const row = node('tr');
            const name = node('td');
            name.title = item.name;
            if (item.source) {
                const open = node('button',label(item));
                open.className = 'link';
                open.title = item.source.path+':'+item.source.line;
                open.addEventListener('click',() => vscode.postMessage({action:'openSource',address:item.address}));
                name.append(open);
            } else name.textContent = label(item);
            const size = node('td',number.format(item.bytes));
            if (active === 'functions') {
                const bar = node('meter');
                bar.max = max;
                bar.value = item.bytes;
                bar.setAttribute('aria-label',item.bytes+' bytes');
                size.append(bar);
            }
            row.append(name,node('td',hex(item.address)),size);
            if (active === 'functions') row.append(node('td',number.format(item.instructionBytes)));
            rows.append(row);
        }
    }
    search.addEventListener('input',() => { query = search.value; update(); });
    update();
}

function treeNode(item, ancestors) {
    const details = node('details');
    details.append(node('summary',label(item)+' В· '+number.format(item.bytes)+' B В· '+hex(item.address)));
    details.addEventListener('toggle',() => {
        if (!details.open || details.childElementCount > 1) return;
        const path = new Set([...ancestors,item.address]);
        const group = node('div');
        group.className = 'branch';
        const children = [...new Set(item.calls.map(call => call.target))];
        for (const address of children) {
            const child = functions.get(address);
            if (child && !path.has(address)) group.append(treeNode(child,path));
            else group.append(node('p',child ? label(child)+' В· recursion' : address === null ? 'Indirect call' : hex(address)));
        }
        if (!children.length) group.append(node('p','No outgoing calls in the linked code'));
        details.append(group);
    });
    return details;
}

function callTree() {
    const input = node('select');
    input.setAttribute('aria-label','Root function');
    const candidates = [...report.functions].sort((a,b) => label(a).localeCompare(label(b)));
    for (const item of candidates) {
        const option = node('option',label(item));
        option.value = item.address;
        input.append(option);
    }
    const root = selectedFunction ?? report.functions.find(row => row.name === '_START')?.address ?? candidates[0]?.address;
    const tree = node('div');
    const update = () => {
        const selected = functions.get(Number(input.value));
        tree.replaceChildren();
        if (selected) {
            const first = treeNode(selected,new Set());
            tree.append(first);
            first.open = true;
        }
    };
    input.value = root ?? '';
    input.addEventListener('change',() => { selectedFunction = Number(input.value); update(); });
    main.append(input,tree);
    update();
}

function viewLocals() {
    const table = node('table');
    tableHeader(table,['Function','Name','Location','Bytes']);
    const body = node('tbody');
    for (const local of report.locals || []) {
        const row = node('tr');
        for (const value of [label({name:local.scope}),local.name,local.location,local.bytes ?? 'вЂ”']) {
            row.append(node('td',value));
        }
        body.append(row);
    }
    table.append(body);
    main.append(table);
}

function signed(value) {
    if (value === undefined) return '—';
    return (value > 0 ? '+' : '')+number.format(value);
}

function deltaCell(value) {
    const cell = node('td',signed(value));
    if (value !== undefined && value !== 0) cell.className = value > 0 ? 'increase' : 'decrease';
    return cell;
}

function comparisonSummary() {
    const builds = node('div');
    builds.className = 'memory';
    for (const [title, build] of [['Baseline',comparison.before],['Comparison',comparison.after]]) {
        const card = node('section');
        card.append(node('h2',title),node('p',build.name+' · '+[build.target,build.profile,build.fpu].join(' · ')),
            optimizationFlags(build.optimizationFlags),node('p',build.location));
        builds.append(card);
    }
    const table = node('table');
    tableHeader(table,['Memory','Baseline (B)','Comparison (B)','Δ (B)']);
    const body = node('tbody');
    for (const metric of comparison.comparison.memory) {
        const row = node('tr');
        row.append(node('td',metric.label),node('td',metric.before === undefined ? '—' : number.format(metric.before)),
            node('td',metric.after === undefined ? '—' : number.format(metric.after)),deltaCell(metric.delta));
        body.append(row);
    }
    table.append(body);
    main.append(builds,table);
}

function comparisonSize(row, side) {
    const symbol = row[side];
    if (!symbol) return node('td','—');
    const size = number.format(symbol.bytes);
    const cell = node('td');
    cell.title = 'Address '+hex(symbol.address);
    if (symbol.loadAddress !== undefined) cell.title += '\nLoad address '+hex(symbol.loadAddress);
    if (symbol.hasSource) {
        const button = node('button',size);
        button.className = 'link';
        button.title = (side === 'before' ? 'Open baseline source' : 'Open comparison source')+' · '+hex(symbol.address);
        button.setAttribute('aria-label',button.title+' · '+row.name);
        button.addEventListener('click',() => vscode.postMessage({action:'openSource',side,address:symbol.address}));
        cell.append(button);
    } else cell.textContent = size;
    return cell;
}

function comparisonTable() {
    const areFunctions = active === 'functions';
    const rows = comparison.comparison[active];
    const controls = node('div');
    controls.className = 'filters';
    const search = node('input');
    search.type = 'search';
    search.placeholder = 'Filter by name or address';
    search.setAttribute('aria-label',search.placeholder);
    search.value = query;
    controls.append(search);
    if (areFunctions) {
        const label = node('label');
        const unchanged = node('input');
        unchanged.type = 'checkbox';
        unchanged.checked = showUnchanged;
        unchanged.addEventListener('change',() => { showUnchanged = unchanged.checked; update(); });
        label.append(unchanged,'Show unchanged');
        controls.append(label);
    }
    const count = node('span');
    count.setAttribute('aria-live','polite');
    controls.append(count);
    const table = node('table');
    const columns = [['Name','name',row => row.name],
        ['Baseline (B)','before',row => row.before?.bytes],
        ['Comparison (B)','after',row => row.after?.bytes],
        ['Δ size (B)','bytes',row => row.delta?.bytes]];
    if (areFunctions) columns.push(['Δ instructions (B)','instructionBytes',row => row.delta?.instructionBytes],
        ['Δ call sites','callSites',row => row.delta?.callSites]);
    const buttons = columns.map(([caption,key]) => {
        const button = node('button',caption);
        button.addEventListener('click',() => {
            ascending = sortKey === key ? !ascending : true;
            sortKey = key;
            update();
        });
        return button;
    });
    tableHeader(table,[...buttons,'Change']);
    const body = node('tbody');
    table.append(body);
    const scroll = node('div');
    scroll.className = 'table-scroll';
    scroll.append(table);
    main.append(controls,scroll);

    function update() {
        const filter = query.trim().toLowerCase();
        const getValue = columns.find(([,key]) => key === sortKey)?.[2] ?? columns[0][2];
        const visible = rows.filter(row => (!areFunctions || showUnchanged || row.status !== 'unchanged')
            && [row.name,label(row),...['before','after'].flatMap(side => row[side] ? [hex(row[side].address)] : [])]
                .some(value => value.toLowerCase().includes(filter)));
        visible.sort((a,b) => {
            const left = getValue(a), right = getValue(b);
            if (left === undefined && right !== undefined) return 1;
            if (right === undefined && left !== undefined) return -1;
            const delta = sortKey === 'name' ? left.localeCompare(right) : (left ?? 0)-(right ?? 0);
            return (ascending ? delta : -delta) || a.name.localeCompare(b.name);
        });
        count.textContent = visible.length+' / '+rows.length;
        buttons.forEach((button,index) => {
            const [caption,key] = columns[index];
            button.textContent = caption+(key === sortKey ? ascending ? ' ↑' : ' ↓' : '');
            button.parentElement.setAttribute('aria-sort',key === sortKey ? ascending ? 'ascending' : 'descending' : 'none');
        });
        body.replaceChildren();
        for (const item of visible) {
            const row = node('tr');
            const name = node('td',areFunctions ? label(item) : item.name);
            name.title = item.name;
            row.append(name,comparisonSize(item,'before'),comparisonSize(item,'after'),deltaCell(item.delta?.bytes));
            if (areFunctions) row.append(deltaCell(item.delta?.instructionBytes),deltaCell(item.delta?.callSites));
            row.append(node('td',item.status === 'unmatched' ? 'Ambiguous name'
                : item.status.charAt(0).toUpperCase()+item.status.slice(1)));
            body.append(row);
        }
        if (!visible.length) {
            const row = node('tr');
            const message = node('td',filter ? 'No matching entries' : 'No differences');
            message.colSpan = columns.length+1;
            row.append(message);
            body.append(row);
        }
    }

    search.addEventListener('input',() => { query = search.value; update(); });
    update();
}

function render() {
    main.replaceChildren();
    for (const button of navigation.children) button.setAttribute('aria-pressed',String(button.dataset.tab === active));
    if (comparison) {
        if (active === 'summary') comparisonSummary();
        else comparisonTable();
    } else if (active === 'summary') summary();
    else if (active === 'calls') callTree();
    else if (active === 'locals') viewLocals();
    else viewTable();
}

function setupNavigation() {
    navigation.replaceChildren();
    for (const [key,title] of comparison ? compareTabs : tabs) {
        const button = node('button',title);
        button.dataset.tab = key;
        button.addEventListener('click',() => {
            active = key;
            query = '';
            sortKey = comparison ? 'bytes' : key === 'functions' ? 'bytes' : 'address';
            ascending = comparison ? true : key !== 'functions';
            render();
        });
        navigation.append(button);
    }
}

window.addEventListener('message',event => {
    const payload = event.data;
    const wasComparison = Boolean(comparison);
    if (payload.kind === 'comparison') {
        comparison = payload;
        document.querySelector('#project').textContent = 'Compare Build Statistics';
        document.querySelector('#build').textContent = payload.before.profile+' → '+payload.after.profile;
    } else if (payload.kind === 'statistics') {
        report = payload.report;
        comparison = undefined;
        functions = new Map(report.functions.map(row => [row.address,row]));
        document.querySelector('#project').textContent = report.name;
        document.querySelector('#build').textContent = [report.target,report.profile,report.fpu].join(' · ');
    } else return;
    if (!navigation.children.length || wasComparison !== Boolean(comparison)) {
        active = 'summary';
        query = '';
        showUnchanged = false;
        setupNavigation();
    }
    const actions = document.querySelector('#actions');
    const button = node('button',comparison ? 'Swap builds' : 'Compare with…');
    button.addEventListener('click',() => vscode.postMessage({action:comparison ? 'swap' : 'compare'}));
    actions.replaceChildren(button);
    render();
    vscode.postMessage({action:'rendered'});
});
vscode.postMessage({action:'ready'});
