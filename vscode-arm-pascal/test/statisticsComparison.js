'use strict';

const vscode = require('vscode');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const vm = require('node:vm');
const { compareReports } = require('../src/statisticsComparison');

class Element {
    constructor(tag) {
        this.tag = tag;
        this.children = [];
        this.attributes = {};
        this.dataset = {};
        this.listeners = {};
        this.value = '';
        this.text = '';
    }

    append(...children) {
        for (const child of children) {
            if (typeof child === 'object') child.parentElement = this;
            this.children.push(child);
        }
    }

    replaceChildren(...children) {
        this.children = [];
        this.text = '';
        this.append(...children);
    }

    get textContent() {
        return this.text+this.children.map(child => typeof child === 'string' ? child : child.textContent).join('');
    }

    set textContent(value) {
        this.children = [];
        this.text = value;
    }

    addEventListener(type, listener) { this.listeners[type] = listener; }
    setAttribute(name, value) { this.attributes[name] = value; }
    action(type) { this.listeners[type](); }
}

function elements(root, tag) {
    return root.children.flatMap(child => typeof child !== 'object' ? []
        : [...(child.tag === tag ? [child] : []), ...elements(child,tag)]);
}

function testView(script, hostScript, before, after, comparison) {
    const buildLabel = vm.runInNewContext(hostScript + '\nbuildLabel;', {
        module: {},
        require(name) {
            if (name === 'vscode') return {workspace: {asRelativePath: uri => uri}};
            if (name === './statisticsComparison') return {compareReports};
            return require(name);
        },
    });
    const label = data => buildLabel({uri:'build-statistics.json', data});
    const ids = Object.fromEntries(['project','build','actions','content','sections'].map(id => [id, new Element('div')]));
    const actions = [];
    let message;
    vm.runInNewContext(script, {
        document: {querySelector:selector => ids[selector.slice(1)], createElement:tag => new Element(tag)},
        window: {addEventListener:(_event, listener) => { message = listener; }},
        acquireVsCodeApi: () => ({postMessage: value => actions.push(value)}),
    });
    function update(data) { message({data}); }
    function click(container, text) {
        const button = elements(container,'button').find(item => item.textContent.startsWith(text));
        assert(button, text);
        button.action('click');
    }
    const baseline = {...before, optimizationFlags:['-O2']};
    const optimized = {...after, optimizationFlags:['-O3','-Os']};
    const build = {kind:'comparison', before:label(baseline), after:label(optimized), comparison};
    const displayedFlags = () => elements(ids.content,'code').map(item => item.textContent);
    update(build);
    assert.equal(ids.project.textContent,'Compare Build Statistics');
    assert.deepEqual(displayedFlags(),['-O2','-O3 -Os']);
    assert.match(ids.content.textContent,/-9[,.\s]?108/);
    click(ids.sections,'Sections');
    assert.match(ids.content.textContent,/\.text.*-9[,.\s]?108/);
    click(ids.sections,'Functions');
    const filter = elements(ids.content,'input').find(input => input.type === 'search');
    filter.value = 'SETPWMTIMER';
    filter.action('input');
    const [setPwm] = elements(elements(ids.content,'tbody')[0],'tr');
    assert.match(setPwm.textContent,/SETPWMTIMER/i);
    assert.equal(elements(elements(ids.content,'tbody')[0],'tr').length,1);
    click(ids.content,'Δ size');
    const sort = elements(ids.content,'th').find(item => item.textContent.startsWith('Δ size'));
    assert.equal(sort.attributes['aria-sort'],'descending');

    const routine = comparison.functions.find(row => row.name.includes('SETPWMTIMER$'));
    const link = elements(setPwm,'button').find(button => button.title.startsWith('Open comparison source'));
    assert(link, 'The compared source link is missing');
    link.action('click');
    const open = actions.at(-1);
    assert.equal(open.action,'openSource');
    assert.equal(open.side,'after');
    assert.equal(open.address,routine.after.address);

    filter.value = '';
    filter.action('input');
    const checkbox = elements(ids.content,'input').find(input => input.type === 'checkbox');
    const changed = elements(elements(ids.content,'tbody')[0],'tr').length;
    checkbox.checked = true;
    checkbox.action('change');
    assert.equal(elements(elements(ids.content,'tbody')[0],'tr').length,comparison.functions.length);
    assert(changed < comparison.functions.length, 'Unchanged functions should be hidden initially');

    click(ids.actions,'Swap builds');
    assert.equal(actions.at(-1).action,'swap');
    update({...build,before:build.after,after:build.before,comparison:compareReports(after,before)});
    click(ids.sections,'Summary');
    assert.equal(ids.build.textContent,'release → debug');
    assert.deepEqual(displayedFlags(),['-O3 -Os','-O2']);
    assert.match(ids.content.textContent,/\+9[,.\s]?108/);

    const legacy = {...before};
    delete legacy.optimizationFlags;
    update({...build,before:label(legacy)});
    assert.match(elements(ids.content,'section')[0].textContent,/Optimization flags · Not recorded/);
    assert.deepEqual(displayedFlags(),['-O3 -Os']);

    update({kind:'statistics',report:optimized});
    assert.deepEqual(displayedFlags(),['-O3 -Os']);
    for (const historical of [legacy,{...legacy,optimizationFlags:[]}]) {
        update({kind:'statistics',report:historical});
        assert.match(ids.content.textContent,/Optimization flags · Not recorded/);
        assert.deepEqual(displayedFlags(),[]);
    }
    const withReservations = {...optimized, memory:{...optimized.memory, fixedRamReserved:48,
        fixedRamReservations:[
            {name:'Fixed DTCM storage',address:0x20001000,bytes:32},
            {name:'UART2 RX DMA buffer',address:0x20001100,bytes:16}],
        fixedDTCMStorage:{address:0x20001000,bytes:32},
        fixedDTCMRecord:{address:0x20001004,bytes:16},
    }};
    update({kind:'statistics',report:withReservations});
    assert.match(ids.content.textContent,/Fixed RAM reservations.*Fixed DTCM storage0x2000100032/);
    assert.match(ids.content.textContent,/UART2 RX DMA buffer0x2000110016.*48 bytes reserved/);
    assert.match(ids.content.textContent,/Fixed DTCM record .*16 bytes at 0x20001004/);
    const previous = {...baseline, memory:{...baseline.memory, fixedRamReserved:32}};
    const withDelta = compareReports(previous,withReservations);
    assert.deepEqual(withDelta.memory.at(-1),{label:'Fixed RAM reservations',before:32,after:48,delta:16});
    const oldComparison = compareReports(legacy,withReservations);
    assert.deepEqual(oldComparison.memory.at(-1),{label:'Fixed RAM reservations',before:undefined,after:48,delta:undefined});
    update({...build,before:label(legacy),after:label(withReservations),comparison:oldComparison});
    const reservedRow = elements(ids.content,'tr').find(row => row.textContent.startsWith('Fixed RAM reservations'));
    assert.deepEqual(reservedRow.children.map(cell => cell.textContent),
        ['Fixed RAM reservations','\u2014','48','\u2014']);
    update({kind:'statistics',report:optimized});
    assert.equal(ids.project.textContent,before.name);
    click(ids.sections,'Functions');
    assert.match(ids.content.textContent,/SETPWMTIMER/i);
    click(ids.actions,'Compare with');
    assert.equal(actions.at(-1).action,'compare');
}

exports.run = async function () {
    const root = vscode.workspace.workspaceFolders[0].uri.fsPath;
    const source = path.join(root,'build','parallel-f401-size','pwm-scales');
    const files = ['debug','release'].map(profile => path.join(source,profile,'build-statistics.json'));
    const result = {status:'running', installedExtensionChanged:false, compilerInvoked:false, cases:[]};
    const panels = [];
    const done = name => result.cases.push(name);
    async function waitRendered(opened) {
        assert(opened?.panel, 'Statistics panel was not created');
        panels.push(opened.panel);
        assert.equal(opened.panel.viewType,'armPascalStatistics');
        const timer = setTimeout(() => opened.panel.dispose(),10000);
        try {
            assert(await opened.rendered,'Statistics webview did not render');
        } finally {
            clearTimeout(timer);
        }
    }
    try {
        const ext = vscode.extensions.getExtension('local-arm-pascal.arm-pascal');
        assert(ext, 'Extension not discovered');
        const api = await ext.activate();
        result.extensionVersion = ext.packageJSON.version;
        result.vsCodeVersion = vscode.version;
        const commands = await vscode.commands.getCommands(true);
        assert(commands.includes('armPascal.compareStatistics'));
        const uris = files.map(file => vscode.Uri.file(file));
        const [before,after] = await Promise.all(files.map(async file => JSON.parse(await fs.readFile(file,'utf8'))));
        const comparison = compareReports(before,after);
        const size = comparison.memory.find(row => row.label === 'Flash used');
        assert.deepEqual(size,{label:'Flash used',before:28525,after:19417,delta:-9108});
        assert.equal(comparison.memory.find(row => row.label === 'Static RAM').delta,0);
        assert.equal(comparison.memory.find(row => row.label === 'Thumb instructions').delta,-9202);
        assert.equal(comparison.sections.find(row => row.name === '.text').delta.bytes,-9108);
        assert.equal(comparison.sections.find(row => row.name === '.bss').delta.bytes,0);
        const timer = comparison.functions.find(row => row.name.includes('SETPWMTIMER$'));
        assert.notEqual(timer.before.address,timer.after.address);
        assert.equal(timer.delta.instructionBytes,-236);
        assert.equal(timer.delta.callSites,timer.after.callSites-timer.before.callSites);
        done('matching_builds_by_symbol_not_address');

        const example = {name:'dup',address:16,bytes:4,instructionBytes:4,calls:[]};
        const ambiguous = compareReports({...before,functions:[example,example]}, {...after,functions:[example]});
        assert.equal(ambiguous.functions.length,3);
        assert(ambiguous.functions.every(row => row.status === 'unmatched' && row.delta === null));
        const different = compareReports({...before,sections:[{name:'.gone',address:16,bytes:5}]},
            {...after,sections:[{name:'.new',address:20,bytes:7}]});
        assert(different.sections.some(row => row.status === 'removed' && row.delta.bytes === -5));
        assert(different.sections.some(row => row.status === 'added' && row.delta.bytes === 7));
        done('added_removed_and_ambiguous_names');

        const script = await fs.readFile(path.join(ext.extensionPath,'resources','statistics.js'),'utf8');
        const hostScript = await fs.readFile(path.join(ext.extensionPath,'src','statistics.js'),'utf8');
        testView(script,hostScript,before,after,comparison);
        done('actual_optimization_flags_in_single_and_swapped_comparison_views');
        done('fixed_ram_reservations_in_single_and_comparison_views');
        done('search_sort_show_unchanged_swap_and_source_messages');

        await waitRendered(await api.showStatistics(uris[0]));
        done('single_report_in_isolated_extension_host');
        const broken = path.join(root,'tmp','vscode-statistics-comparison-test','mismatched-report');
        await fs.mkdir(broken,{recursive:true});
        const brokenFile = path.join(broken,'build-statistics.json');
        await fs.writeFile(brokenFile,JSON.stringify(after));
        await fs.writeFile(path.join(broken,'build-result.json'),JSON.stringify({
            status:'passed', sha256:before.sha256, statistics:{json:'build-statistics.json'},
        }));
        assert.equal(await vscode.commands.executeCommand('armPascal.compareStatistics',uris[0],vscode.Uri.file(brokenFile)),false);
        done('mismatched_statistics_rejected_by_the_compare_command');
        const opened = await vscode.commands.executeCommand('armPascal.compareStatistics',...uris);
        await waitRendered(opened);
        assert.equal(opened.panel.title,'Compare Build Statistics');
        done('comparison_command_renders_saved_reports_in_isolated_extension_host');
        result.inputs = [before,after].map((report,index) => ({path:path.relative(root,files[index]),
            sha256:report.sha256, target:report.target, profile:report.profile}));
        result.flash = size;
        result.staticRam = comparison.memory.find(row => row.label === 'Static RAM');
        result.instructions = comparison.memory.find(row => row.label === 'Thumb instructions');
        result.status = 'passed';
    } catch (error) {
        result.status = 'failed';
        result.error = String(error.stack || error);
        throw error;
    } finally {
        panels.forEach(panel => panel.dispose());
        await fs.writeFile(path.join(root,'reports','vscode-build-comparison-tests.json'),JSON.stringify(result,null,2)+'\n');
    }
};
