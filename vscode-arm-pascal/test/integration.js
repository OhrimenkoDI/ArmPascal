'use strict';
const vscode = require('vscode');
const assert = require('assert');
const fs = require('fs');
const path = require('path');

exports.run = async function () {
    const root = vscode.workspace.workspaceFolders[0].uri.fsPath;
    const report = { cases: [], hardwareTested: false };
    const dest = path.join(root, 'reports', 'vscode-extension-tests.json');
    function done(name) { report.cases.push(name); console.log('PASS:', name); }
    async function runTask(task) {
        return new Promise(async (resolve, reject) => {
            let execution;
            const timeout = setTimeout(() => { subscription.dispose(); reject(new Error('Task timeout')); }, 60000);
            const subscription = vscode.tasks.onDidEndTaskProcess(event => {
                if (event.execution === execution) {
                    clearTimeout(timeout); subscription.dispose(); resolve(event.exitCode);
                }
            });
            try { execution = await vscode.tasks.executeTask(task); }
            catch (e) { clearTimeout(timeout); subscription.dispose(); reject(e); }
        });
    }
    try {
        const ext = vscode.extensions.getExtension('local-arm-pascal.arm-pascal');
        assert(ext, 'Extension not discovered');
        const api = await ext.activate();
        assert(vscode.extensions.getExtension('marus25.cortex-debug'), 'Cortex-Debug missing');
        const folder = vscode.workspace.workspaceFolders[0];
        const commands = await vscode.commands.getCommands(true);
        for (const command of ['build', 'flash', 'debug', 'configure', 'doctor', 'showStatistics', 'compareStatistics']) {
            assert(commands.includes('armPascal.' + command));
        }
        done('extension_activation_and_commands');
        const doc = await vscode.workspace.openTextDocument(path.join(root, 'fpc-arm/examples/OopBlink.pp'));
        assert.strictEqual(doc.languageId, 'pascal');
        done('pascal_language_registration');
        const conf = JSON.parse(await api.invoke(folder, 'debug-config'));
        assert.strictEqual(conf.type, 'cortex-debug');
        assert.strictEqual(conf.runToEntryPoint, 'PASCALMAIN');
        for (const file of [conf.serverpath, conf.gdbPath, ...conf.configFiles]) assert(fs.existsSync(file), file);
        done('debug_configuration_and_tool_paths');
        const tasks = await vscode.tasks.fetchTasks({ type: 'arm-pascal' });
        assert(tasks.some(t => t.definition.action === 'build'));
        done('task_provider');
        assert.strictEqual(await runTask(api.task(folder, 'build', undefined, 'debug')), 0);
        const build = JSON.parse(fs.readFileSync(path.join(root, 'fpc-arm/build/vscode/build-result.json')));
        assert.strictEqual(build.profile, 'debug'); assert.strictEqual(build.status, 'passed');
        done('real_compiler_build_inside_vscode');
        const statsFile = path.join(root, 'fpc-arm/build/vscode', build.statistics.json);
        const stats = JSON.parse(fs.readFileSync(statsFile));
        assert.strictEqual(stats.sha256,build.sha256);
        assert.strictEqual(stats.memory.flashUsed,build.flashBytes);
        const {panel,rendered} = await api.showStatistics(vscode.Uri.file(statsFile));
        assert.strictEqual(panel.viewType,'armPascalStatistics');
        const closeOnTimeout = setTimeout(() => panel.dispose(), 10000);
        try {
            assert(panel.webview.html.includes('Build Statistics'));
            assert(await rendered, 'Statistics webview did not render');
        } finally {
            clearTimeout(closeOnTimeout);
            panel.dispose();
        }
        done('statistics_generated_and_webview_rendered');

        const fixture = path.join(root, 'tmp/vscode-extension-test/fixture');
        fs.mkdirSync(fixture, { recursive: true });
        const source = path.join(fixture, 'Broken.pp');
        fs.writeFileSync(source, 'program Broken;\n{$mode objfpc}\nbegin\n  ThisIdentifierDoesNotExist;\nend.\n');
        const project = JSON.parse(fs.readFileSync(path.join(root, 'arm-pascal.json')));
        for (const key of ['compiler', 'rtl', 'board']) project[key] = path.resolve(root, project[key]);
        project.name = 'Broken'; project.source = 'Broken.pp'; project.output = 'out';
        const projectFile = path.join(fixture, 'arm-pascal.json');
        fs.writeFileSync(projectFile, JSON.stringify(project, null, 2));
        await vscode.workspace.openTextDocument(source);
        const badTask = api.task(folder, 'build', projectFile, 'debug');
        assert.notStrictEqual(await runTask(badTask), 0);
        const until = Date.now() + 10000;
        let diagnostics;
        do {
            diagnostics = vscode.languages.getDiagnostics(vscode.Uri.file(source));
            if (diagnostics.some(d => d.range.start.line === 3 && /Identifier not found/i.test(d.message))) break;
            await new Promise(resolve => setTimeout(resolve, 100));
        } while (Date.now() < until);
        assert(diagnostics.some(d => d.range.start.line === 3 && /Identifier not found/i.test(d.message)), JSON.stringify(diagnostics));
        assert(!fs.existsSync(path.join(fixture, 'out/build-result.json')), 'Failed build left success marker');
        assert(!fs.existsSync(path.join(fixture, 'out/build-statistics.json')), 'Failed build left statistics');
        done('compiler_failure_and_clickable_source_diagnostics');
        report.status = 'passed';
    } catch (e) {
        report.status = 'failed'; report.error = String(e.stack || e); throw e;
    } finally {
        fs.mkdirSync(path.dirname(dest), { recursive: true });
        fs.writeFileSync(dest, JSON.stringify(report, null, 2));
    }
};
