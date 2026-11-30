
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'support'))
from detail_study_events import TRANSPORT_NOTICE, study_events


def stream(*items):
    return '\n'.join(json.dumps(event) for event in items)


def item(kind, phase='completed', **data):
    return dict(type='item.' + phase, item=dict(type=kind, **data))


class StudyEvents(unittest.TestCase):
    def test_known_transport_fallback_is_recorded_and_success_is_still_required(self):
        fallback = TRANSPORT_NOTICE + 'stream disconnected before completion: tls handshake eof'
        reply = item('agent_message', text='{"note":"observed"}')
        usage = dict(input_tokens=100, output_tokens=20)
        output = stream(item('error', message=fallback), reply, dict(type='turn.completed', usage=usage))
        self.assertEqual(study_events(output), (usage, reply['item']['text'], [fallback]))
        self.assertIsNone(study_events(stream(item('error', message=fallback)))[0])

    def test_tool_started_other_error_and_terminal_failure_are_rejected(self):
        for event in (item('command_execution', phase='started'), item('error', message='unrelated'),
                      dict(type='turn.failed')):
            with self.subTest(event=event), self.assertRaises(ValueError):
                study_events(stream(event))


if __name__ == '__main__':
    unittest.main()
