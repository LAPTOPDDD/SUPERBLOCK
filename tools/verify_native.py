"""Exercise the registered Windows launcher and real Firefox framing, without HTTP."""
import json
import struct
import subprocess
import time
from pathlib import Path

root = Path(__file__).resolve().parents[1]
host = subprocess.Popen(['cmd.exe', '/d', '/c', '.native\\run.cmd'], cwd=root,
                        stdin=subprocess.PIPE, stdout=subprocess.PIPE)


def send(i, op, **payload):
    data = json.dumps(dict(id=i, op=op, payload=payload)).encode()
    host.stdin.write(struct.pack('=I', len(data)) + data)
    host.stdin.flush()


def receive(i):
    size, = struct.unpack('=I', host.stdout.read(4))
    reply = json.loads(host.stdout.read(size))
    assert reply['id'] == i and 'error' not in reply, reply
    return reply['data']


try:
    send(1, 'health')
    print(receive(1)['ai'])
    send(2, 'rules', domain='example.org')
    receive(2)
    send(3, 'dom', domain='example.org', candidates=[dict(uid='layout', height=4000, hasAdLabel=True)])
    assert receive(3)['results'][0]['action'] == 'allow'
    send(4, 'scan', domain='example.org', candidates=[dict(uid='card', width=300, height=250,
         hasAdAttr=True, hasAdLabel=True, textSnippet='Реклама erid: 12345')])
    time.sleep(0.15)
    start = time.perf_counter()
    send(5, 'net', url='https://ads.example.net/rtb/bid?erid=123', page_url='https://example.org')
    print(receive(5), 'round trip ms:', round((time.perf_counter() - start)*1000, 2))
    result = receive(4)['findings'][0]
    print(result)
    assert result['ok'] and result['model'] != 'guard'
finally:
    host.stdin.close()
    host.wait(timeout=30)
