"""Firefox Native Messaging host. Reserve stdout exclusively for framed JSON."""
import asyncio
import json
import os
import struct
import sys


def receive():
    header = sys.stdin.buffer.read(4)
    if not header:
        return None
    length, = struct.unpack('=I', header)
    if length > 16 * 1024 * 1024:
        raise ValueError('Native message too large')
    return json.loads(sys.stdin.buffer.read(length))


async def serve(output):
    from . import engine as e
    routes = {
        'health': (e.health, None), 'net': (e.score_net, e.NetCheckRequest),
        'dom': (e.score_dom, e.DomBatchRequest),
        'feedback': (e.submit_feedback, e.FeedbackRequest), 'retrain': (e.retrain, None),
        'rules': (e.get_rules, lambda domain: str(domain)),
    }

    async def handle(message):
        request_id = message['id']
        try:
            handler, model = routes[message['op']]
            result = await handler(model(**message['payload'])) if model else await handler()
            data = json.dumps({'id': request_id, 'data': result}, ensure_ascii=False, allow_nan=False).encode()
            if len(data) >= 1024 * 1024:
                raise ValueError('Response exceeds Firefox message limit')
        except Exception as exc:
            data = json.dumps({'id': request_id, 'error': str(exc)[:500]}).encode()
        output.write(struct.pack('=I', len(data)) + data)
        output.flush()

    tasks = set()
    while (message := await asyncio.to_thread(receive)) is not None:
        task = asyncio.create_task(handle(message))
        tasks.add(task)
        task.add_done_callback(tasks.discard)
    await asyncio.gather(*tasks)


if __name__ == '__main__':
    if os.name == 'nt':
        import msvcrt
        for stream in (sys.stdin, sys.stdout):
            msvcrt.setmode(stream.fileno(), os.O_BINARY)
    with os.fdopen(os.dup(sys.stdout.fileno()), 'wb') as output:
        os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
        asyncio.run(serve(output))
