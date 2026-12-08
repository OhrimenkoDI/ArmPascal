'use strict';
const vscode = require('vscode');
const path = require('path');
const fs = require('fs');
const { execFile } = require('child_process');
const { showStatistics, compareStatistics } = require('./statistics');
let context, output;

function config(folder) { return vscode.workspace.getConfiguration('armPascal', folder.uri); }
function projectPath(folder, project) {
    return path.resolve(folder.uri.fsPath, project || config(folder).get('projectFile', 'arm-pascal.json'));
}
function backend() { return context.asAbsolutePath('backend/arm_pascal.py'); }
function folders() {
    return (vscode.workspace.workspaceFolders || []).filter(f => fs.existsSync(projectPath(f)));
}
async function selectFolder() {
    if (!vscode.workspace.isTrusted) throw new Error('Trust this workspace before building firmware.');
    const all = folders();
    const editor = vscode.window.activeTextEditor;
    const current = editor && vscode.workspace.getWorkspaceFolder(editor.document.uri);
    if (current && all.some(f => f.uri.toString() === current.uri.toString())) return current;
    if (all.length === 1) return all[0];
    if (!all.length) throw new Error('Open the folder containing arm-pascal.json.');
    const picked = await vscode.window.showQuickPick(all.map(folder => ({ label: folder.name, folder })));
    return picked && picked.folder;
}
function task(folder, action, project, profile) {
    const definition = { type: 'arm-pascal', action, project: project || 'arm-pascal.json',
        profile: profile || config(folder).get('profile', 'debug') };
    const execution = new vscode.ProcessExecution(config(folder).get('pythonPath', 'python'),
        [backend(), action, '--project', projectPath(folder, project), '--profile', definition.profile],
        { cwd: folder.uri.fsPath, env: { PYTHONIOENCODING: 'utf-8' } });
    const result = new vscode.Task(definition, folder, action === 'flash' ? 'Flash' : 'Build',
        'ARM Pascal', execution, ['$arm-pascal', '$arm-pascal-warning']);
    if (action === 'build') result.group = vscode.TaskGroup.Build;
    result.presentationOptions = { reveal: vscode.TaskRevealKind.Always, panel: vscode.TaskPanelKind.Dedicated, clear: true };
    return result;
}
function invoke(folder, action) {
    return new Promise((resolve, reject) => {
        execFile(config(folder).get('pythonPath', 'python'),
            [backend(), action, '--project', projectPath(folder)],
            { cwd: folder.uri.fsPath, windowsHide: true, timeout: 30000, maxBuffer: 2 * 1024 * 1024,
              env: { ...process.env, PYTHONIOENCODING: 'utf-8' } },
            (error, stdout, stderr) => error ? reject(new Error(stderr || stdout || error.message)) : resolve(stdout));
    });
}
async function save() {
    if (!await vscode.workspace.saveAll(false)) throw new Error('Save source files before building.');
}
async function execute(action) {
    const folder = await selectFolder(); if (!folder) return;
    if (vscode.debug.activeDebugSession) throw new Error('Stop the debug session before rebuilding or flashing.');
    await save();
    return vscode.tasks.executeTask(task(folder, action));
}
async function debug() {
    const folder = await selectFolder(); if (!folder) return false;
    if (vscode.debug.activeDebugSession) throw new Error('Stop the current debug session first.');
    await save();
    const conf = JSON.parse(await invoke(folder, 'debug-config'));
    // Debug always uses the explicit debug build task from the workspace/provider.
    return vscode.debug.startDebugging(folder, conf);
}
async function configure() {
    const folder = await selectFolder(); if (!folder) return;
    const conf = JSON.parse(await invoke(folder, 'debug-config'));
    const files = {
        'tasks.json': { version: '2.0.0', tasks: [{ label: 'ARM Pascal: Build', type: 'arm-pascal', action: 'build',
            project: config(folder).get('projectFile'), profile: 'debug', group: { kind: 'build', isDefault: true },
            problemMatcher: ['$arm-pascal', '$arm-pascal-warning'] }] },
        'launch.json': { version: '0.2.0', configurations: [conf] },
        'extensions.json': { recommendations: ['local-arm-pascal.arm-pascal', 'marus25.cortex-debug'] }
    };
    const directory = vscode.Uri.joinPath(folder.uri, '.vscode');
    await vscode.workspace.fs.createDirectory(directory);
    for (const [name, value] of Object.entries(files)) {
        const uri = vscode.Uri.joinPath(directory, name);
        try {
            await vscode.workspace.fs.stat(uri);
            // Existing user configuration is left intact. Show a mergeable snippet.
            output.appendLine(`${uri.fsPath} already exists. Configuration:\n${JSON.stringify(value, null, 2)}`);
        } catch (e) {
            if (e.code !== 'FileNotFound') throw e;
            await vscode.workspace.fs.writeFile(uri, Buffer.from(JSON.stringify(value, null, 2) + '\n'));
        }
    }
    output.show(true);
    vscode.window.showInformationMessage('ARM Pascal configured. Alt-F9: build; F5: debug; F11: step into.');
}
function activate(ctx) {
    context = ctx;
    output = vscode.window.createOutputChannel('ARM Pascal');
    ctx.subscriptions.push(output);
    const refresh = () => vscode.commands.executeCommand('setContext', 'armPascal.project', folders().length > 0);
    refresh();
    const watcher = vscode.workspace.createFileSystemWatcher('**/arm-pascal.json');
    ctx.subscriptions.push(watcher, watcher.onDidCreate(refresh), watcher.onDidDelete(refresh),
        vscode.workspace.onDidChangeWorkspaceFolders(refresh));
    ctx.subscriptions.push(vscode.tasks.registerTaskProvider('arm-pascal', {
        provideTasks() { return folders().flatMap(f => [task(f, 'build', undefined, 'debug'), task(f, 'flash')]); },
        resolveTask(t) {
            if (!t.scope || typeof t.scope === 'number') return undefined;
            if (!['build', 'flash'].includes(t.definition.action)) return undefined;
            const resolved = task(t.scope, t.definition.action, t.definition.project, t.definition.profile);
            resolved.name = t.name; return resolved;
        }
    }));
    const handlers = { build: () => execute('build'), flash: () => execute('flash'), debug, configure,
        showStatistics: () => showStatistics(context),
        compareStatistics: (before, after) => compareStatistics(context, before, after),
        doctor: async () => { const f = await selectFolder(); if (f) { output.appendLine(await invoke(f, 'doctor')); output.show(true); } } };
    for (const [name, handler] of Object.entries(handlers)) {
        ctx.subscriptions.push(vscode.commands.registerCommand('armPascal.' + name, async (...args) => {
            try { return await handler(...args); }
            catch (e) { output.appendLine(String(e.stack || e)); vscode.window.showErrorMessage('ARM Pascal: ' + e.message); return false; }
        }));
    }
    const status = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Left, 5);
    status.text = '$(tools) ARM Pascal'; status.tooltip = 'Build ARM Pascal (Alt-F9)'; status.command = 'armPascal.build';
    if (folders().length) status.show();
    ctx.subscriptions.push(status);
    return { task, invoke, debug, projectPath, showStatistics:uri => showStatistics(context,uri) };
}
exports.activate = activate;
exports.deactivate = function () {};
