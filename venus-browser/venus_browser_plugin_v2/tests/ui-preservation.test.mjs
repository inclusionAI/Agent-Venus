import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
const expected = {"sidepanel.css": "2d3d64b1bcb7d1311e3f1c7812c61d942a87e6d9b385f6c353a0bd96c3ace23f", "page-assistant.js": "662a195fb3bb7ce0e21f998fc85efb0f702d3f822e5e38329f3230dc096d0f0e"};
test('Original UI remains unchanged outside the step card styles and trajectory setting and scrolling layout and floating title overflow',()=>{
  for(const [file,digest] of Object.entries(expected)) {
    let bytes=readFileSync(new URL('../'+file,import.meta.url));
    if(file==='page-assistant.js') bytes=Buffer.from(bytes.toString()
      .replace(".copy { flex: 1; min-width: 0; }",".copy { min-width: 0; }")
      .replace(".task { display: block; overflow: hidden;",".task { overflow: hidden;")
      .replace(".state-label { display: block; flex: 1; min-width: 0; overflow: hidden;",".state-label { display: block; overflow: hidden;"));
    if(file==='sidepanel.html') bytes=Buffer.from(bytes.toString().replace('        <label class="checkbox-row" id="trajectory-setting">\n          <input id="save-action-screenshots" type="checkbox" aria-describedby="trajectory-help">\n          <span>保存执行前截图</span>\n        </label>\n        <p id="trajectory-help" class="security-note">自动保存设置，从下次启动任务生效。每个 action 执行前的截图保存到任务目录的 trajectory/ 中。</p>\n\n',''));
    if(file==='sidepanel.css') bytes=Buffer.from(bytes.toString()
      .replace('  height: 100dvh;\n  min-height: 0;\n  overflow: hidden;','  min-height: 100vh;')
      .replace('.settings-panel {\n  grid-row: 4;\n  min-height: 0;\n  max-height: 45dvh;\n  overflow-y: auto;\n','.settings-panel {\n')
      .replace('.conversation { grid-row: 5; min-height: 0; overflow-y: auto; overscroll-behavior-y: contain;','.conversation { min-height: 0; overflow-y: auto;')
      .replace('.composer { grid-row: 6;','.composer {'));
    if(file==='sidepanel.css') bytes=Buffer.from(bytes.toString().replace(/\.step-card \{[\s\S]*?(?=\n\n\.composer)/,()=>".step-card { border: 1px solid var(--line); border-radius: 12px; background: var(--surface); overflow: hidden; }\n.step-header { display: flex; align-items: center; gap: 8px; padding: 8px 10px; border-bottom: 1px solid var(--line); color: var(--muted); font-size: 10px; }\n.step-number { color: var(--brand-dark); font-weight: 800; }\n.step-phase { margin-left: auto; }\n.step-action { padding: 10px; color: #3f267a; background: #f7f3ff; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 11px; white-space: pre-wrap; overflow-wrap: anywhere; }\n.step-think { margin: 0; padding: 9px 10px 10px; color: var(--muted); font-size: 11px; line-height: 1.5; white-space: pre-wrap; }\n.step-result { margin: 0; padding: 8px 10px; border-top: 1px dashed var(--line); color: var(--green); font-size: 10px; white-space: pre-wrap; overflow-wrap: anywhere; }"));
    assert.equal(createHash('sha256').update(bytes).digest('hex'),digest,file);
  }
});
