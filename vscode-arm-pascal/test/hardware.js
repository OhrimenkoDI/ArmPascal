'use strict';
const vscode = require('vscode');
const assert = require('assert');
const fs = require('fs');
const path = require('path');
exports.run = async function () {
    const root = vscode.workspace.workspaceFolders[0].uri.fsPath;
    const folder = vscode.workspace.workspaceFolders[0];
    const report = { cases: [], hardwareTested: false };
    const stopped = []; const waiters = []; const traffic = [];
    const tracker = vscode.debug.registerDebugAdapterTrackerFactory('cortex-debug', {
        createDebugAdapterTracker() { return {
            onDidSendMessage(message) {
                traffic.push(message);
                if (message.type === 'event' && message.event === 'stopped') {
                    if (waiters.length) waiters.shift()(message.body); else stopped.push(message.body);
                }
            }
        }; }
    });
    function stop() {
        if (stopped.length) return Promise.resolve(stopped.shift());
        return new Promise((resolve, reject) => {
            const timer = setTimeout(() => reject(new Error('Timed out waiting for debugger stop')), 25000);
            waiters.push(v => { clearTimeout(timer); resolve(v); });
        });
    }
    const source = path.join(root, 'fpc-arm/examples/OopBlink.pp');
    const lines = fs.readFileSync(source, 'utf8').split(/\r?\n/);
    const line = lines.findIndex(s => s.trim() === 'SelfTestDone;');
    const breakpoint = new vscode.SourceBreakpoint(new vscode.Location(vscode.Uri.file(source),new vscode.Position(line,0)));
    let session;
    try {
        const ext = vscode.extensions.getExtension('local-arm-pascal.arm-pascal');
        const api = await ext.activate();
        await vscode.debug.addBreakpoints([breakpoint]);
        const cfg = JSON.parse(await api.invoke(folder, 'debug-config'));
        cfg.showDevDebugOutput = 'raw';
        assert(await vscode.debug.startDebugging(folder, cfg));
        let entry, stack;
        // Cortex-Debug emits a temporary entry stop before runToEntryPoint.
        // Wait for the real source frame, not its cortex-debug-dummy frame.
        for (let attempt = 0; attempt < 4; attempt++) {
            entry = await stop();
            session = vscode.debug.activeDebugSession;
            assert(session);
            stack = await session.customRequest('stackTrace',{ threadId: entry.threadId, startFrame:0,levels:4 });
            if (stack.stackFrames.some(f => f.source && /OopBlink\.pp$/i.test(f.source.path))) break;
        }
        assert(stack.stackFrames.some(f => f.source && /OopBlink\.pp$/i.test(f.source.path)),JSON.stringify(stack));
        report.cases.push('flash_verify_and_entry_stop_in_pascal_source');
        await session.customRequest('continue',{threadId:entry.threadId});
        const hit = await stop();
        const frames = await session.customRequest('stackTrace',{threadId:hit.threadId,startFrame:0,levels:4});
        const frame = frames.stackFrames[0];
        assert.strictEqual(frame.line,line+1,JSON.stringify(frame));
        report.cases.push('source_breakpoint');
        const value = await session.customRequest('evaluate',{expression:'SELFTESTRESULT',frameId:frame.id,context:'watch'});
        report.selfTestWatch = value;
        assert(/1611465472|600d0300/i.test(value.result),JSON.stringify(value));
        const object = await session.customRequest('evaluate',{expression:'COUNTER',frameId:frame.id,context:'watch'});
        report.objectWatch = object;
        assert(object.variablesReference>0,JSON.stringify(object));
        report.objectFields = await session.customRequest('variables',{variablesReference:object.variablesReference});
        report.cases.push('pascal_watch_and_object_fields');
        await session.customRequest('next',{threadId:hit.threadId});
        await stop(); report.cases.push('source_step_over');
        vscode.debug.removeBreakpoints([breakpoint]);
        await session.customRequest('continue',{threadId:hit.threadId});
        await new Promise(resolve=>setTimeout(resolve,300));
        await session.customRequest('pause',{threadId:hit.threadId});
        await stop(); report.cases.push('continue_and_pause');
        // Leave the tested LED firmware running after disconnect.
        await session.customRequest('continue',{threadId:hit.threadId});
        report.hardwareTested=true; report.status='passed';
    } catch (e) {
        report.status='failed'; report.error=String(e.stack||e); throw e;
    } finally {
        if (vscode.debug.activeDebugSession) await vscode.debug.stopDebugging(vscode.debug.activeDebugSession);
        tracker.dispose(); vscode.debug.removeBreakpoints([breakpoint]);
        fs.writeFileSync(path.join(root,'reports/vscode-hardware-tests.json'),JSON.stringify(report,null,2));
        fs.writeFileSync(path.join(root,'reports/hardware/vscode-dap.json'),JSON.stringify(traffic,null,2));
    }
};
