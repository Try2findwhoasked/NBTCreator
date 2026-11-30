
"""Read the recorded Codex CLI events for a single bounded study call."""
import json

TRANSPORT_NOTICE = 'Falling back from WebSockets to HTTPS transport. '


def study_events(stdout):
    usage, message, notices = None, None, []
    for line in stdout.splitlines():
        if not line.strip():
            continue
        event = json.loads(line)
        kind = event.get('type')
        if kind == 'turn.failed':
            raise ValueError('试验模型回合失败')
        if kind == 'turn.completed':
            if usage is not None:
                raise ValueError('试验调用出现了多个完成回合')
            usage = event.get('usage')
        if kind not in ('item.started', 'item.updated', 'item.completed'):
            continue
        item = event['item']
        item_type = item['type']
        if item_type == 'agent_message':
            if kind == 'item.completed':
                message = item['text']
        elif item_type == 'error' and str(item.get('message', '')).startswith(TRANSPORT_NOTICE):
            if kind == 'item.completed':
                notices.append(item['message'])
        elif item_type != 'reasoning':
            raise ValueError('试验模型调用使用了额外工具或报告了其他错误')
    return usage, message, notices
