"""128 places on macOS, with the 256 open files that a program gets there: callers-mac.py <deskweaved>, on a machine that is thrown away."""
import json, os, resource, socket, ssl, subprocess, sys, threading, time
PORT, CROWD = 17160, 200
def hello(id): return json.dumps({"id": 1, "type": "kdeconnect.identity", "body": {"deviceId": id, "deviceName": "Phone",
    "deviceType": "phone", "protocolVersion": 8, "tcpPort": 1716, "incomingCapabilities": [], "outgoingCapabilities": []}}).encode() + b"\n"
for n in range(1, CROWD + 1): subprocess.run(["sudo", "ifconfig", "lo0", "alias", f"127.9.0.{n}"], check=True)
for name in "known", "other": subprocess.run(f"openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 3650 -subj /CN={'a' * 32} -keyout {name}.key -out {name}.pem 2>/dev/null", shell=True, check=True)
for d in "d/data/trusted", "d/config", "d/run": os.makedirs(d)
json.dump({"mdns": False, "icon": False}, open("d/config/config.json", "w"))
json.dump({"deviceId": "a" * 32, "deviceName": "Phone", "deviceType": "phone", "protocolVersion": 8, "certificate": open("known.pem").read(), "pairedAt": 1,
    "lastAddress": "127.0.0.1", "allow": []}, open(f"d/data/trusted/{'a' * 32}.json", "w"))
subprocess.run("chmod -R go-rwx d", shell=True)
env = dict(os.environ, DESKWEAVE_TCP_PORT=str(PORT), DESKWEAVE_UDP_PORT="0", DESKWEAVE_DISCOVERY_TARGETS="", DESKWEAVE_TEST_MODE="1",
    **{f"DESKWEAVE_{k.upper()}_DIR": os.path.abspath("d/" + k) for k in ("config", "data", "run")}); env["DESKWEAVE_RUNTIME_DIR"] = env.pop("DESKWEAVE_RUN_DIR")
service = subprocess.Popen(["sh", "-c", 'ulimit -n 256; exec "$0"', os.path.abspath(sys.argv[1])], env=env, stderr=open("log", "w"))
resource.setrlimit(resource.RLIMIT_NOFILE, (8000, resource.getrlimit(resource.RLIMIT_NOFILE)[1]))
time.sleep(2)
stop, held = False, []
def crowd():
    while not stop:
        begin = time.monotonic()
        for n in range(1, CROWD + 1):
            s = socket.socket(); s.settimeout(1)
            try: s.bind((f"127.9.0.{n}", 0)); s.connect(("127.0.0.1", PORT)); s.sendall(hello(f"f{n:031x}"))
            except OSError: pass
            held.append(s)
            if len(held) > 2500: held.pop(0).close()
        time.sleep(max(0, 0.51 - (time.monotonic() - begin)))
def slow(address, id, cert):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); context.load_cert_chain(cert + ".pem", cert + ".key")
    try:
        s = socket.create_connection(("127.0.0.1", PORT), 5, (address, 0)); s.sendall(hello(id)); time.sleep(0.8)
        t = context.wrap_socket(s, server_side=True); t.settimeout(5)
        if not t.recv(1): return False
        t.sendall(hello(id)); t.settimeout(1.2)
        while t.recv(65536): pass
        return False
    except TimeoutError: return True
    except OSError: return False
crowd = threading.Thread(target=crowd); crowd.start(); time.sleep(3)
files, known = [], []
for _ in range(5):
    known.append(slow("127.0.0.1", "a" * 32, "known"))
    files.append(sum(line.startswith("f") and line[1:].strip().isdigit() for line in subprocess.run(["lsof", "-nP", "-p", str(service.pid), "-Ff"], capture_output=True, text=True).stdout.split("\n")))
    time.sleep(0.6)
stop = True; crowd.join()
print("MAC open files of 256:", files, "| known, 0.8 s slow, got in:", known, "| ended:", service.poll(), "|", open("log").read().count("nobody can be let in"), "times without files", flush=True)
service.terminate(); print(open("log").read()[-400:])
sys.exit(not (all(known) and max(files) < 200 and max(files) > 120))
