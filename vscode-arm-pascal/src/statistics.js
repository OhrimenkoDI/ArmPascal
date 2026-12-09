'use strict';
const vscode = require('vscode');
const path = require('path');
const { compareReports } = require('./statisticsComparison');

async function reportAt(uri) {
    const marker = vscode.Uri.joinPath(uri.with({path: path.posix.dirname(uri.path)}), 'build-result.json');
    const decode = async file => JSON.parse(Buffer.from(await vscode.workspace.fs.readFile(file)).toString('utf8'));
    const result = await decode(marker);
    if (result.status !== 'passed' || result.statistics?.json !== 'build-statistics.json') {
        throw new Error('This directory has no successful build statistics.');
    }
    const report = await decode(uri);
    if (report.version !== 1 || typeof result.sha256 !== 'string'
        || !/^[a-f\d]{64}$/i.test(result.sha256) || report.sha256 !== result.sha256) {
        throw new Error('The statistics do not match the successful build.');
    }
    if (!report.memory || !Array.isArray(report.sections) || !Array.isArray(report.functions)) {
        throw new Error('The build statistics are incomplete.');
    }
    return report;
}

async function pickReport(placeHolder, exclude) {
    const uris = await vscode.workspace.findFiles('**/build-statistics.json', '**/{node_modules,.git}/**', 100);
    const options = [];
    for (const uri of uris) {
        if (uri.toString() === exclude?.toString()) continue;
        try {
            const data = await reportAt(uri);
            options.push({label:data.name, description:data.target+' · '+data.profile,
                detail:vscode.workspace.asRelativePath(uri), uri, data,
                time:(await vscode.workspace.fs.stat(uri)).mtime});
        } catch {
            // Failed, incomplete or in-progress builds are excluded.
        }
    }
    options.sort((a,b) => b.time-a.time);
    const chosen = await vscode.window.showQuickPick([...options,{label:'Open build-statistics.json…'}], {placeHolder});
    if (!chosen || chosen.uri) return chosen;
    const files = await vscode.window.showOpenDialog({canSelectMany:false,filters:{'Build statistics':['json']}});
    if (!files?.length) return undefined;
    const [uri] = files;
    return {uri, data:await readStatistics(uri)};
}

async function readStatistics(uri) {
    if (path.posix.basename(uri.path) !== 'build-statistics.json') throw new Error('Select build-statistics.json.');
    return reportAt(uri);
}

function buildLabel({uri, data}) {
    return {name:data.name, target:data.target, profile:data.profile, fpu:data.fpu,
        optimizationFlags:data.optimizationFlags, location:vscode.workspace.asRelativePath(uri)};
}

async function openSource(data, address) {
    const source = data.functions.find(row => row.address === address)?.source;
    if (!source || !path.isAbsolute(source.path) || !Number.isInteger(source.line) || source.line < 1) return;
    const uri = vscode.Uri.file(source.path);
    if (!vscode.workspace.getWorkspaceFolder(uri)) return;
    const doc = await vscode.workspace.openTextDocument(uri);
    const line = Math.min(source.line-1,doc.lineCount-1);
    await vscode.window.showTextDocument(doc, {viewColumn:vscode.ViewColumn.Beside,
        selection:new vscode.Range(line,0,line,0)});
}

function createStatisticsPanel(context, before, after) {
    const resources = vscode.Uri.joinPath(context.extensionUri,'resources');
    const panel = vscode.window.createWebviewPanel('armPascalStatistics',
        after ? 'Compare Build Statistics' : before.data.name+' · Build Statistics',
        vscode.ViewColumn.Active, {enableScripts:true,localResourceRoots:[resources]});
    const script = panel.webview.asWebviewUri(vscode.Uri.joinPath(resources,'statistics.js'));
    const style = panel.webview.asWebviewUri(vscode.Uri.joinPath(resources,'statistics.css'));
    const html = `<!doctype html><html lang="en"><head><meta charset="utf-8">
      <meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src ${panel.webview.cspSource}; style-src ${panel.webview.cspSource};">
      <meta name="viewport" content="width=device-width, initial-scale=1"><link rel="stylesheet" href="${style}">
      <title>ARM Pascal Build Statistics</title></head><body>
      <header><div><h1 id="project">Build Statistics</h1><p id="build"></p></div><div id="actions"></div></header>
      <nav id="sections" aria-label="Build statistics sections"></nav><main id="content"></main>
      <script src="${script}" defer></script></body></html>`;

    const publish = () => panel.webview.postMessage(after
        ? {kind:'comparison', before:buildLabel(before), after:buildLabel(after), comparison:compareReports(before.data, after.data)}
        : {kind:'statistics', report:before.data});
    let markRendered;
    const rendered = new Promise(resolve => { markRendered = resolve; });
    const listener = panel.webview.onDidReceiveMessage(async message => {
        try {
            if (message?.action === 'ready') {
                await publish();
            } else if (message?.action === 'rendered') {
                markRendered(true);
            } else if (message?.action === 'compare' && !after) {
                const selected = await pickReport('Choose the build to compare against the open report', before.uri);
                if (selected) createStatisticsPanel(context, before, selected);
            } else if (message?.action === 'swap' && after) {
                [before, after] = [after, before];
                await publish();
            } else if (message?.action === 'openSource' && Number.isInteger(message.address)) {
                const selected = message.side === 'after' ? after : before;
                if (selected) await openSource(selected.data, message.address);
            }
        } catch (error) {
            vscode.window.showErrorMessage('ARM Pascal: '+error.message);
        }
    });
    panel.onDidDispose(() => { listener.dispose(); markRendered(false); });
    panel.webview.html = html;
    return {panel,rendered};
}

async function showStatistics(context, uri) {
    const selected = uri ? {uri,data:await readStatistics(uri)} : await pickReport('Choose a successful ARM Pascal build');
    if (selected) return createStatisticsPanel(context, selected);
}

async function compareStatistics(context, beforeUri, afterUri) {
    const before = beforeUri ? {uri:beforeUri, data:await readStatistics(beforeUri)}
        : await pickReport('Choose the baseline build');
    if (!before) return;
    const after = afterUri ? {uri:afterUri, data:await readStatistics(afterUri)}
        : await pickReport('Choose the build to compare against the baseline', before.uri);
    if (after) return createStatisticsPanel(context, before, after);
}

module.exports = {showStatistics, compareStatistics};
