"""Prepare conversation history for the chat API."""
from copy import deepcopy
import re


def prepare_midtrain_messages(messages):
    """Merge summary turns and expose the leading think block as API reasoning.

    Normalize each assistant's think block before concatenating adjacent
    assistants. Only the first block is split out: subsequent historical blocks
    remain in content. Never cross a tool
    response or absorb a new turn into an outstanding tool-call group.
    """
    merged = []
    for source in messages:
        message = deepcopy(source)
        if message.get('role') == 'assistant':
            content = message.get('content') or ''
            if not isinstance(content, str):
                raise TypeError('Midtrain assistant history must have text content')
            if 'reasoning_content' in message:
                # Also accept already prepared history without double-wrapping it.
                reasoning = message.pop('reasoning_content') or ''
                content = f'<think>\n{reasoning}\n</think>\n\n{content}'
            else:
                content = content.strip()
                if '<think>' in content and '</think>' in content:
                    before, _, after = content.partition('</think>')
                    reasoning = before.rstrip('\n').rsplit('<think>', 1)[-1].lstrip('\n').strip()
                    content = '<think>\n' + reasoning + '\n</think>\n\n' + after.lstrip('\n')
            message['content'] = content
            if (merged and merged[-1].get('role') == 'assistant'
                    and not merged[-1].get('tool_calls')):
                previous = merged[-1]
                previous['content'] += content
                if message.get('tool_calls'):
                    previous['tool_calls'] = message['tool_calls']
                continue
        merged.append(message)

    for message in merged:
        if message.get('role') != 'assistant':
            continue
        match = re.match(r'^<think>\n(.*?)\n</think>\n\n', message['content'], re.DOTALL)
        if match:
            message['reasoning_content'] = match.group(1)
            message['content'] = message['content'][match.end():]
    return merged
