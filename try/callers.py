"""Who gets in while many call: callers.py <deskweaved>. As root, on a machine that is thrown away."""
import json, os, resource, shutil, socket, ssl, subprocess, sys, threading, time
from collections import deque
PORT, RUNS, LONGEST = 17160, 5, 15
def sh(line): subprocess.run(line, shell=True, check=True)
def hello(id): return json.dumps({"id": 1, "type": "kdeconnect.identity", "body": {"deviceId": id, "deviceName": "Phone",
    "deviceType": "phone", "protocolVersion": 8, "tcpPort": 1716, "incomingCapabilities": [], "outgoingCapabilities": []}}).encode() + b"\n"

def strangers(first, count, all, seconds, ids="own"):
    end, line, calls = time.monotonic() + seconds, [], 0
    fresh, held, start = deque(), deque(), time.monotonic()
    while time.monotonic() < end:
        due = int((time.monotonic() - start) / 0.505 * count)
        while calls < due and time.monotonic() < end:
            n = first + calls % count; calls += 1
            s = socket.socket(); s.setblocking(False)
            s.setsockopt(socket.IPPROTO_IP, 24, 1)
            s.bind((f"127.9.{n >> 8}.{n & 255}", 0)); s.connect_ex(("127.0.0.1", PORT))
            fresh.append((time.monotonic(), s, n))
            if len(fresh) > 50: break
        now = time.monotonic()
        while fresh and now - fresh[0][0] > 0.002:
            _, s, n = fresh.popleft()
            try: s.send(hello(f"{n % (2 * RUNS):032x}" if ids == "forged" else f"f{n:031x}"))
            except OSError: pass
            held.append((now, s))
        while held and now - held[0][0] > 6: held.popleft()[1].close()
        time.sleep(0.001)
    print(f"  strangers {first}: {calls / seconds:.0f} calls a second", flush=True)

def phone(n, address, wait, out):
    time.sleep(wait)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); context.load_cert_chain(f"c{n}.pem", f"k{n}.pem")
    begin, tries = time.monotonic(), 0
    while time.monotonic() - begin < LONGEST:
        tries += 1
        try:
            s = socket.create_connection(("10.77.0.1", PORT), 8, (address, 0)); s.sendall(hello(f"{n:032x}"))
            t = context.wrap_socket(s, server_side=True); t.settimeout(8)
            if not t.recv(1): raise OSError
            t.sendall(hello(f"{n:032x}")); at = time.monotonic() - begin
            t.settimeout(1.5)
            try:
                while t.recv(65536): pass
                raise ConnectionError
            except TimeoutError: out[n] = at; t.close(); return
        except OSError: time.sleep(0.6)

def same():
    """Somebody else behind the router of the first five: each address calls 20 times a second, with the ID of the device."""
    end, held = time.monotonic() + 22, deque()
    while time.monotonic() < end:
        for n in range(RUNS):
            s = socket.socket(); s.setblocking(False); s.bind((f"10.77.0.{10 + n}", 0)); s.connect_ex(("10.77.0.1", PORT)); held.append((time.monotonic(), s, n))
        time.sleep(0.05)
        for at, s, n in list(held)[-60:]:
            try: s.send(hello(f"{n:032x}"))
            except OSError: pass
        while held and time.monotonic() - held[0][0] > 6: held.popleft()[1].close()

def watch(pid, env, cli, stop, seen):
    while not stop.is_set():
        if os.environ.get('QUIET'): return
        try:
            seen["anon"] = max(seen["anon"], next(int(l.split()[1]) for l in open(f"/proc/{pid}/status") if l.startswith("RssAnon")))
            seen["files"] = max(seen["files"], len(os.listdir(f"/proc/{pid}/fd")))
        except OSError: return
        at = time.monotonic()
        try: ok = subprocess.run([cli, "devices", "--json"], env=env, capture_output=True, timeout=10).returncode == 0
        except subprocess.TimeoutExpired: ok = False
        seen["asked"] += 1; seen["answered"] += ok; seen["slowest"] = max(seen["slowest"], time.monotonic() - at)
        stop.wait(0.25)

def status(pid, what): return next(int(l.split()[1]) for l in open(f"/proc/{pid}/status") if l.startswith(what))
def cpu(pid): f = open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split(); return (int(f[11]) + int(f[12])) / 100

def phones(ms):
    out = {}
    all = [threading.Thread(target=phone, args=(n, f"10.77.0.{10 + n}", 0.13 * n, out)) for n in range(2 * RUNS)]
    [t.start() for t in all]; [t.join() for t in all]
    print(json.dumps(out), flush=True)

def cell(program, count, ms, ids="own", limit=1024, rest=False):
    shutil.rmtree("d", ignore_errors=True)
    os.makedirs("d/data/trusted"); os.makedirs("d/config"); os.makedirs("d/run", 0o700)
    open("d/config/config.json", "w").write('{"mdns":false,"icon":false}')
    for n in range(2 * RUNS):
        was = f"10.77.0.{10 + n}" if n < RUNS else "10.99.0.1"
        json.dump({"deviceId": f"{n:032x}", "deviceName": "Phone", "deviceType": "phone", "protocolVersion": 8, "certificate": open(f"c{n}.pem").read(),
            "pairedAt": 1, "lastAddress": was, "allow": []}, open(f"d/data/trusted/{n:032x}.json", "w"))
    sh("chmod -R go-rwx d")
    for side in "ip netns exec near tc qdisc replace dev va", "ip netns exec far tc qdisc replace dev vb": sh(f"{side} root netem delay {ms / 2}ms limit 100000")
    env = dict(os.environ, DESKWEAVE_CONFIG_DIR="d/config", DESKWEAVE_DATA_DIR="d/data", DESKWEAVE_RUNTIME_DIR="d/run", DESKWEAVE_TCP_PORT=str(PORT),
        DESKWEAVE_UDP_PORT="0", DESKWEAVE_DISCOVERY_TARGETS="", DESKWEAVE_TEST_MODE="1")
    for k in list(env):
        if k.endswith("_DIR") and k.startswith("DESKWEAVE"): env[k] = os.path.abspath(env[k])
    service = subprocess.Popen(["ip", "netns", "exec", "near", "prlimit", f"--nofile={limit}:1048576", program], env=env, stderr=open("log", "w"), stdout=subprocess.DEVNULL)
    time.sleep(1.5)
    pid = service.pid; stop = threading.Event(); seen = dict(anon=0, files=0, asked=0, answered=0, slowest=0); before = status(pid, "RssAnon"), cpu(pid)
    w = threading.Thread(target=watch, args=(pid, env, program.replace("deskweaved", "deskweave"), stop, seen)); w.start(); t0 = time.monotonic()
    each = 3; part = count // each
    crowd = [subprocess.Popen(["ip", "netns", "exec", "near", sys.executable, __file__, "strangers", str(i * part), str(part), str(count), "24", "forged" if ids == "forged" else "own"]) for i in range(each)] if count else []
    if ids == "same": crowd.append(subprocess.Popen(["ip", "netns", "exec", "far", sys.executable, __file__, "same"]))
    time.sleep(3)
    got = subprocess.run(["ip", "netns", "exec", "far", sys.executable, __file__, "phones", str(ms)], capture_output=True, text=True)
    if got.returncode: print(got.stderr[-600:])
    got = {int(k): v for k, v in json.loads(got.stdout).items()}
    ended = service.poll() is not None
    if not ended: files = len(os.listdir(f"/proc/{service.pid}/fd"))
    for p in crowd: p.wait()
    stop.set(); w.join(); used = (cpu(pid) - before[1]) / (time.monotonic() - t0) if not ended else 0; after = ""
    if rest and not ended:
        time.sleep(20); a, c = status(pid, "voluntary"), cpu(pid); time.sleep(10)
        after = f" | 20 s later {status(pid, 'RssAnon')} KiB, {len(os.listdir(f'/proc/{pid}/fd'))} files; in 10 s {status(pid, 'voluntary') - a} wake-ups, {cpu(pid) - c:.2f} s"
    service.terminate(); service.wait()
    def say(ns):
        t = sorted(got[n] for n in ns if n in got)
        return f"{len(t)} of {len(ns)}" + (f", {t[0]:.1f}-{t[-1]:.1f} s" if t else "")
    print(f"TABLE | {NAME} | {ids} | {limit} | {count} | {ms} | {say(range(RUNS))} | {say(range(RUNS, 2 * RUNS))} | {'ENDED' if ended else files} | {before[0]} to {seen['anon']} KiB, most files {seen['files']}, {used * 100:.0f} % CPU, commands {seen['answered']} of {seen['asked']}, slowest {seen['slowest']:.1f} s{after}", flush=True)
    if ended or not count: print(open("log").read()[-500:], flush=True)

if sys.argv[1] == "strangers": strangers(*map(int, sys.argv[2:6]), sys.argv[6])
elif sys.argv[1] == "same": same()
elif sys.argv[1] == "phones": phones(int(sys.argv[2]))
else:
    program = os.path.abspath(sys.argv[1])
    resource.setrlimit(resource.RLIMIT_NOFILE, (1048576, 1048576))
    for line in ("ip netns add near", "ip netns add far", "ip link add va netns near type veth peer name vb netns far", "ip -n near addr add 10.77.0.1/24 dev va",
        "ip -n near link set va up", "ip -n near link set lo up", "ip -n far link set vb up", "ip -n far link set lo up"): sh(line)
    for n in range(2 * RUNS):
        sh(f"ip -n far addr add 10.77.0.{10 + n}/24 dev vb")
        sh(f"openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 3650 -subj /CN={n:032x} -keyout k{n}.pem -out c{n}.pem 2>/dev/null")
    NAME = sys.argv[2]
    for c in sys.argv[3].split(): 
        ids, count, ms, limit, rest = c.split(","); cell(program, int(count), int(ms), ids, int(limit), rest == "r")
