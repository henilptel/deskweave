import json, os, socket, subprocess, sys, time
end, strict = sys.argv[1:3]
SSH = ["ssh", "-q", "-i", "key", "-p", "2222", "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null", "-o", "ConnectTimeout=5", "tester@127.0.0.1"]
def res(*w): print("RES", end, strict, *w, flush=True)
def ssh(c, limit=900):
    return subprocess.run([*SSH, c], capture_output=True, text=True, timeout=limit)
def until(what, is_, limit):
    until_ = time.time() + limit
    while time.time() < until_:
        if is_(): return
        time.sleep(3)
    raise SystemExit("RES no " + what)
until("ssh", lambda: ssh("true").returncode == 0, 300)
print(ssh("sudo cloud-init status --wait; tail -5 /var/log/cloud-init-output.log", 1500).stdout[-1500:])
until("session", lambda: "gnome-shell" in ssh("pgrep -u tester -a gnome-shell").stdout, 180)
print(ssh("pgrep -u tester -a gnome-shell; loginctl; dpkg -l | grep -E 'libmutter-14-0|gnome-shell |linux-image'").stdout)
qmp = socket.socket(socket.AF_UNIX); qmp.connect("qmp"); io = qmp.makefile("rw")
io.readline()
def ask(execute, **args):
    io.write(json.dumps({"execute": execute, "arguments": args}) + "\n"); io.flush()
    while True:
        got = json.loads(io.readline())
        if "return" in got or "error" in got: return got
ask("qmp_capabilities")
guest = subprocess.Popen([*SSH, "export XDG_RUNTIME_DIR=/run/user/$(id -u) DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$(id -u)/bus TRY_DIR=/tmp/try; mkdir -p /tmp/try; python3 -u try/guest.py /tmp 1 2>&1"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
def say(c):
    guest.stdin.write(c + "\n"); guest.stdin.flush()
    for line in guest.stdout:
        if line.startswith("SAID"): return line[5:].strip()
        print("guest:", line.rstrip()[:200], flush=True)
    return "GONE"
pid = lambda: ssh("pgrep -o -u tester gnome-shell").stdout.strip()
res("shell", say("ready"), "|", say("look"))
if end.endswith("4"):
    res("four layouts", say("layouts"))
res("capture", say("capture"))
first = pid()
if end.startswith("lock"):
    res("lock", say("lock"))
    if "inside" not in end: res("unlock", say("unlock"))
else:
    res("quit", say("quit"))
res("before", say("look"))
bad = 0
for n in range(20):
    a = ask("device_add", driver="usb-kbd", id="k", bus="xhci.0"); time.sleep(2); one = say("look")
    b = ask("device_del", id="k"); time.sleep(2); two = say("look")
    if n in (0, 1, 19) or "FAILED" in one + two or "error" in a or "error" in b:
        res("round", n + 1, "| in:", one, "| out:", two, a if "error" in a else "", b if "error" in b else "")
    if "FAILED" in one + two or pid() != first: bad = 1; break
res("END rounds", n + 1, "|", "GNOME DIED" if bad else "GNOME LIVES", "| same process", pid() == first)
if not bad:
    if not end.endswith("4"): res("proof, layouts added", say("layouts"))
    for i in 3, 0, 3, 0: res("proof, to layout", i + 1, say(f"layout {i}"), "| same process", pid() == first)
