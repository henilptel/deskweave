"""Two services in networks and screens of their own: what the link does in bad times, and what it costs. As root."""
import json, os, random, re, socket, subprocess as sp, sys, threading, time
KINDS, REPS = sys.argv[1].split(','), int(sys.argv[2]); BIN = os.path.abspath(sys.argv[3]); W = '/tmp/rest'
def sh(c, ok=False):
    r = sp.run(c, shell=True, capture_output=True, text=True)
    if r.returncode and not ok: raise RuntimeError(c + ': ' + r.stderr[-300:])
    return r.stdout
os.makedirs(W, 0o700, True); sh('ip link add br0 type bridge; ip link set br0 up; nft add table bridge x; nft "add chain bridge x f { type filter hook forward priority 0; }"')
class Side:
    def __init__(s, n, i, d):
        s.n, s.d, s.ip, s.lines = n, d, f'192.168.7.{i}', []
        sh(f'ip netns add {n}; ip link add {n}0 type veth peer name eth0 netns {n}; ip link set {n}0 master br0 up; ip -n {n} link set lo up; ip -n {n} link set eth0 up'); s.addr(True)
        for x in 'cdr': os.makedirs(f'{W}/{n}/{x}', 0o700)
        json.dump({'deviceName': n, 'icon': False}, open(f'{W}/{n}/c/config.json', 'w'))
        s.env = {**os.environ, 'HOME': f'{W}/{n}', 'DISPLAY': d, 'XDG_SESSION_TYPE': 'x11', 'DESKWEAVE_CONFIG_DIR': f'{W}/{n}/c', 'DESKWEAVE_DATA_DIR': f'{W}/{n}/d', 'DESKWEAVE_RUNTIME_DIR': f'{W}/{n}/r', 'DESKWEAVE_LOG': 'debug'}
        sp.Popen(['Xvfb', d, '-screen', '0', '1280x800x24', '-nolisten', 'tcp'], stdout=sp.DEVNULL, stderr=sp.DEVNULL); time.sleep(1); s.start()
    def start(s):
        s.p = sp.Popen(['ip', 'netns', 'exec', s.n, BIN + '/deskweaved'], env=s.env, stdout=sp.DEVNULL, stderr=sp.PIPE, text=True, errors='replace'); threading.Thread(target=s.read, args=(s.p,), daemon=True).start()
    def read(s, p):
        for l in p.stderr: s.lines.append((time.time(), l.strip()))
    def addr(s, on): sh(f'ip -n {s.n} addr {"add" if on else "del"} {s.ip}/24 broadcast 192.168.7.255 dev eth0')
    def port(s, on): sh(f'ip link set {s.n}0 {"up" if on else "down"}')
    def event(s): sh(f'ip -n {s.n} link add v type dummy; ip -n {s.n} addr add 10.9.0.1/24 dev v; ip -n {s.n} link set v up; sleep 0.3; ip -n {s.n} link del v')
    def cli(s, *a): r = sp.run(['ip', 'netns', 'exec', s.n, BIN + '/deskweave', *a], env=s.env, capture_output=True, text=True); return r.stdout + r.stderr
    def id(s): return next(m[1] for _, l in s.lines if (m := re.search(r'ready .*device=([\w-]+)', l)))
    def count(s, text, since): return sum(t >= since and text in l for t, l in list(s.lines))
    def copy(s, t): sp.run(['xclip', '-selection', 'clipboard'], input=t, text=True, env=s.env, stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    def open(s):
        path = next(os.path.join(d, f) for d, _, fs in os.walk(f'{W}/{s.n}/r') for f in fs if f.endswith('.sock'))
        c = socket.socket(socket.AF_UNIX); c.connect(path); c.sendall(b'{"id":1,"cmd":"watch","args":{}}\n'); c.recv(999); c.close()
def conns(s): return {tuple(l.split()[2:4]) for l in sh(f'ip netns exec {s.n} ss -Htn state established').split('\n') if ':1716' in l and l.strip()}
def links(): return {c for c in conns(a) if c[::-1] in conns(b)}
def drop(what): sh(f'nft "add rule bridge x f {what} drop"')
def pass_all(): sh('nft flush chain bridge x f')
def comes(f, limit):
    t = time.time()
    while time.time() < t + limit:
        if f(): return round(time.time() - t, 2)
        time.sleep(0.03)
class Dump:
    """Every packet that a sends or gets."""
    def __enter__(s): s.p = sp.Popen('ip netns exec a tcpdump -i eth0 -Uw /tmp/rest/x.pcap 2>/dev/null', shell=True); time.sleep(1); return s
    def __exit__(s, *_):
        time.sleep(0.5); sh('pkill -INT -x tcpdump', True); s.p.wait(); n = lambda f: len(sh(f'tcpdump -nr /tmp/rest/x.pcap "{f}" 2>/dev/null', True).splitlines())
        s.out = dict(all=n('not ip6'), tcp=n('tcp'), calls=n('tcp[tcpflags] & (tcp-syn|tcp-ack) == tcp-syn'), says=n('udp port 1716'), mdns=n('udp port 5353 and not ip6'))
a, b = Side('a', 10, ':81'), Side('b', 20, ':82'); time.sleep(5)
o = a.cli('pair', b.id()); b.cli('accept', re.search(r'\b([0-9A-F]{8})\b', o)[1]); time.sleep(3)
for s, i in (a, b.id()), (b, a.id()):
    for w in 'clipboard', 'files': s.cli('allow', i, w)
time.sleep(4); print('links', links(), flush=True)
def one(k):
    kind, *o = k.split('.'); num = [int(x) for x in o if x.isdigit()]
    if kind == 'packets': # both lose the network like after a restart of the router
        with Dump() as d:
            for s in (a, b): s.port(False); s.addr(False)
            time.sleep(num[0]); t = time.time()
            for s in (a, b): s.port(True); s.addr(True)
            took = comes(links, 150); time.sleep(max(0, 90 - (time.time() - t)))
        return dict(took=took, **d.out, links=len(links()))
    if kind == 'rest': # nothing happens
        with Dump() as d: time.sleep(num[0])
        return d.out
    if kind == 'flap':
        t = time.time()
        with Dump() as d:
            while time.time() < t + num[0]:
                a.port(False); a.addr(False); time.sleep(2); a.port(True); a.addr(True); time.sleep(2)
            took = comes(links, 100)
        return dict(took=took, **d.out, connected=a.count('] connected', t) or a.count(' connected "', t), disconnected=a.count('disconnected', t), looks=a.count('network changed', t))
    if kind == 'slow':
        for s in (a, b): sh(f'ip netns exec {s.n} tc qdisc add dev eth0 root netem delay 150ms loss 10%')
        t, before = time.time(), links()
        with Dump() as d:
            for _ in range(num[0]): a.event(); b.event(); time.sleep(3.5)
        asks = len(sh(f'tcpdump -nvr /tmp/rest/x.pcap "tcp and src host {a.ip} and len <= 60" 2>/dev/null | grep -c "length 0"', True).strip() or '0') and sh('tcpdump -nr /tmp/rest/x.pcap "tcp and src host 192.168.7.10" 2>/dev/null | grep -c "length 0\|length 1:"', True).strip()
        same = before == links(); gone = a.count('disconnected', t) + b.count('disconnected', t); looks = a.count('network changed', t)
        for s in (a, b): sh(f'ip netns exec {s.n} tc qdisc del dev eth0 root')
        return dict(same=same, gone=gone, empty_from_a=asks, **d.out)
    if kind == 'doze': # the other one hears nothing for a while, just when it is asked
        before, t = links(), time.time(); drop('ip saddr 192.168.7.20'); a.event(); time.sleep(num[0]); pass_all(); time.sleep(12)
        return dict(same=before == links() != set(), gone=a.count('disconnected', t) + b.count('disconnected', t))
    if kind == 'both': # both ends are gone, and both call at the same moment
        t = time.time(); drop('ip version 4'); time.sleep(random.uniform(150, 170)); gone = [len(conns(s)) for s in (a, b)]; pass_all(); t = time.time()
        ts = [threading.Thread(target=s.event) for s in (a, b)]
        for x in ts: x.start()
        took = comes(links, 100); time.sleep(12)
        return dict(took=took, gone=gone, links=len(links()), connected=[s.count(' connected "', t) for s in (a, b)], disconnected=[s.count('disconnected', t) for s in (a, b)])
    if kind == 'silent': # nobody notices the break
        x, y = random.sample((a, b), 2); how = o[1]; low = x.id() < y.id()
        begin = time.time(); drop('ip version 4'); time.sleep(num[0]); pass_all(); time.sleep(random.uniform(1, 3)); t = time.time(); had = [len(conns(x)), len(conns(y))]
        if how == 'open': x.open()
        if how == 'copy': x.copy(f'text {t}')
        if how == 'file': x.cli('send', y.id(), '/etc/hostname')
        took = comes(links, 200)
        return dict(took=took, had=had, low=low)
    if kind == 'ten': # b is away; ten copies one after the other
        sh('ip link set b0 down'); time.sleep(160); gone = len(conns(a))
        with Dump() as d:
            for i in range(10): a.copy(f'ten {i} {time.time()}'); time.sleep(0.1)
            time.sleep(4)
        n = len({l.split(' > ')[0] for l in sh('tcpdump -nr /tmp/rest/x.pcap "arp and dst host 192.168.7.20" 2>/dev/null', True).splitlines()})
        sh('ip link set b0 up'); return dict(**d.out, gone=gone, arp=n, tries=a.count('outgoing TCP connect to 192.168.7.20', time.time() - 9))
for r in range(REPS):
    for k in KINDS:
        if comes(links, 150) is None: a.cli('connect', b.ip); comes(links, 20)
        time.sleep(random.uniform(3, 32) if k.startswith('silent') else 12)
        print(json.dumps(dict(k=k, **(one(k) or {}))), flush=True)
for s in (a, b): print(f'--- {s.n}', *(l[-150:] for _, l in s.lines[-25:]), sep='\n')
