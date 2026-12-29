import {CORE_POLICY, NATIVE_PROTOCOL, PROMPT_SOURCES} from './prompt-templates.js';
export {PROMPT_SOURCES};

// PromptUnitCompiler.compile_static with native_tool_calling enabled.
export function compileSystemPrompt() {
  const policy = CORE_POLICY
    .replaceAll('{fork_policy}', '')
    .replace(/^#{1,6}[ \t]+user task[ \t]*\n[ \t]*\{task\}/gim, '')
    .replaceAll('{task}', 'the task in the initial user message')
    .replaceAll('complete the user task below.', 'complete the task in the initial user message.');
  return [['core_policy', policy], ['model_protocol_adapter', NATIVE_PROTOCOL]]
    .filter(([, content]) => content.trim())
    .map(([name, content]) => `<${name}>\n${content.trim()}\n</${name}>`)
    .join('\n\n');
}
