"""Exercise the stdio protocol without accessing a model, credentials or a network."""

import sys
import unittest

from codex_session import CodexSession


SERVER = """
import json, sys, time
def emit(**msg):
    print(json.dumps(msg), flush=True)
mode = sys.argv[1]
n = 0
for line in sys.stdin:
    msg = json.loads(line)
    method, p = msg['method'], msg['params']
    if method == 'initialized':
        continue
    if method == 'initialize':
        emit(id=msg['id'], result={})
    if method == 'thread/start':
        assert p['ephemeral'] and p['isolatedDynamicTools'] and p['dynamicTools'] == []
        assert p['selectedCapabilityRoots'] == p['environments'] == []
        emit(id=msg['id'], result=dict(thread=dict(id='one', ephemeral=True),
             model='mock', isolatedDynamicTools=mode != 'unsafe', instructionSources=[]))
    if method == 'turn/start':
        assert p['threadId'] == 'one'
        n += 1
        turn = str(n)
        emit(id=msg['id'], result=dict(turn=dict(id=turn)))
        if mode == 'timeout':
            time.sleep(10)
        data = dict(threadId='one', turnId=turn)
        item = dict(type='agentMessage', text=p['input'][0]['text'] + turn)
        emit(method='item/completed', params=dict(data, item=item))
        item['text'] = 'foreign'
        emit(method='item/completed', params=dict(data, threadId='other', item=item))
        emit(method='item/completed', params=dict(data, turnId='stale', item=item))
        total = dict(inputTokens=10*n, outputTokens=2*n, cachedInputTokens=3*n, totalTokens=12*n)
        if mode == 'regress' and n == 2:
            total.update(inputTokens=9, totalTokens=13)
        emit(method='thread/tokenUsage/updated', params=dict(data, tokenUsage=dict(total=total)))
        if mode == 'tool':
            emit(method='item/completed', params=dict(data, item=dict(type='commandExecution')))
        status = 'failed' if mode == 'fail' else 'completed'
        emit(method='turn/completed', params=dict(threadId='one', turn=dict(id=turn, status=status)))
"""


def session(mode="ok", **kwargs):
    return CodexSession("mock", command=(sys.executable, "-I", "-c", SERVER, mode), **kwargs)


class ThreadProtocol(unittest.TestCase):
    def test_one_thread_incremental_inputs_and_cumulative_usage(self):
        with session() as client:
            self.assertEqual(client.ask("task"), "task1")
            self.assertEqual(client.ask("receipt"), "receipt2")
            self.assertEqual(client.thread_id, "one")
            self.assertEqual(client.usage, dict(input_tokens=20, cached_input_tokens=6, output_tokens=4))
        with self.assertRaises(RuntimeError):
            with client:
                self.fail()

    def test_reject_unisolated_thread(self):
        with self.assertRaisesRegex(RuntimeError, "isolation"):
            with session("unsafe"):
                self.fail()

    def test_failed_attempt_keeps_usage(self):
        for mode in ("fail", "tool"):
            with session(mode) as client, self.assertRaises(RuntimeError):
                client.ask("task")
            self.assertEqual(client.usage["input_tokens"], 10)

    def test_reject_usage_regression(self):
        with session("regress") as client:
            client.ask("task")
            with self.assertRaisesRegex(RuntimeError, "cumulative"):
                client.ask("receipt")

    def test_timeout_closes_process(self):
        client = session("timeout", timeout=1)
        with self.assertRaises(TimeoutError), client:
            client.ask("task")
        self.assertIsNotNone(client._server.poll())
