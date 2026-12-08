'use strict';
const vscode = require('vscode');
const path = require('path');

async function reportAt(uri) {
    const marker = vscode.Uri.joinPath(uri.with({path: path.posix.dirname(uri.path)}), 'build-result.json');
    const decode = async file => JSON.parse(Buffer.from(await vscode.workspace.fs.readFile(file)).toString('utf8'));
    const result = await decode(marker);
    if (result.status !== 'passed' || result.statistics?.json !== 'build-statistics.json') {
        throw new Error('This directory has no successful build statistics.');
    }
    const report = await decode(uri);
    if (report.version !== 1 || report.sha256 !== result.sha256) {
        throw new Error('The statistics do not match the successful build.');
    }
    return report;
}

async function pickReport() {
    const uris = await vscode.workspace.findFiles('**/build-statistics.json', '**/{node_modules,.git}/**', 100);
    const options = [];
    for (const uri of uris) {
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
    const chosen = await vscode.window.showQuickPick([...options,{label:'Open build-statistics.json…'}],
        {placeHolder:'Choose a successful ARM Pascal build'});
    if (!chosen || chosen.uri) return chosen;
    const files = await vscode.window.showOpenDialog({canSelectMany:false,filters:{'Build statistics':['json']}});
    if (!files?.length) return undefined;
    const [uri] = files;
    if (path.basename(uri.fsPath) !== 'build-statistics.json') throw new Error('Select build-statistics.json.');
    return {uri, data:await reportAt(uri)};
}

async function showStatistics(context, uri) {
    const selected = uri ? {uri,data:await reportAt(uri)} : await pickReport();
    if (!selected) return;
    const {data} = selected;
    const resources = vscode.Uri.joinPath(context.extensionUri,'resources');
    const panel = vscode.window.createWebviewPanel('armPascalStatistics', data.name+' · Build Statistics',
        vscode.ViewColumn.Active, {enableScripts:true,localResourceRoots:[resources]});
    const script = panel.webview.asWebviewUri(vscode.Uri.joinPath(resources,'statistics.js'));
    const style = panel.webview.asWebviewUri(vscode.Uri.joinPath(resources,'statistics.css'));
    const html = `<!doctype html><html lang="en"><head><meta charset="utf-8">
      <meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src ${panel.webview.cspSource}; style-src ${panel.webview.cspSource};">
      <meta name="viewport" content="width=device-width, initial-scale=1"><link rel="stylesheet" href="${style}">
      <title>ARM Pascal Build Statistics</title></head><body>
      <header><h1 id="project">Build Statistics</h1><p id="build"></p></header>
      <nav id="sections" aria-label="Build statistics sections"></nav><main id="content"></main>
      <script src="${script}" defer></script></body></html>`;
    let markRendered;
    const rendered = new Promise(resolve => { markRendered = resolve; });
    const listener = panel.webview.onDidReceiveMessage(async message => {
        if (message?.action === 'ready') {
            await panel.webview.postMessage(data);
        } else if (message?.action === 'rendered') {
            markRendered(true);
        } else if (message?.action === 'openSource' && Number.isInteger(message.address)) {
            const source = data.functions.find(row => row.address === message.address)?.source;
            if (!source || !path.isAbsolute(source.path) || !Number.isInteger(source.line) || source.line < 1) return;
            const uri = vscode.Uri.file(source.path);
            if (!vscode.workspace.getWorkspaceFolder(uri)) return;
            try {
                const doc = await vscode.workspace.openTextDocument(uri);
                const line = Math.min(source.line-1,doc.lineCount-1);
                await vscode.window.showTextDocument(doc, {viewColumn:vscode.ViewColumn.Beside,
                    selection:new vscode.Range(line,0,line,0)});
            } catch (error) {
                vscode.window.showErrorMessage('Cannot open source: '+error.message);
            }
        }
    });
    panel.onDidDispose(() => { listener.dispose(); markRendered(false); });
    panel.webview.html = html;
    return {panel,rendered};
}

module.exports = {showStatistics};
