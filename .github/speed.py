"""Two services in two network namespaces: files against folders with one file each. A folder is confirmed today, so
its extra time is the most that an answer for each file can cost. Run as root: speed.py <folder with the binaries>."""
import os, re, statistics, subprocess as sp, sys, time
from pathlib import Path

BIN, ROOT = Path(sys.argv[1]).resolve(), Path("/tmp/speed")
SMALL, TIMES = 1000, int(os.environ.get("TIMES", 5))
sh = lambda *a, **k: sp.run(a, check=True, capture_output=True, text=True, **k).stdout
IP = {"a": "10.9.0.1", "b": "10.9.0.2"}

def env(who):
    d = {k: str(ROOT / who / k) for k in ("run", "config", "data", "home")}
    for p in d.values(): Path(p).mkdir(parents=True, exist_ok=True, mode=0o700)
    return {"PATH": os.environ["PATH"], "HOME": d["home"], "DESKWEAVE_RUNTIME_DIR": d["run"], "DESKWEAVE_CONFIG_DIR": d["config"],
            "DESKWEAVE_DATA_DIR": d["data"], "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nonexistent"}

def cli(who, *args, ok=True):
    r = sp.run(["ip", "netns", "exec", who, BIN / "deskweave", *args], env=env(who), capture_output=True, text=True)
    LAST[0] = f"{who} {args}: {r.stdout} {r.stderr}"
    if ok and r.returncode: raise SystemExit(f"{who} {args}: {r.stdout} {r.stderr}")
    return r

LAST = [""]

def until(what, f, limit=60):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        if f(): return
        time.sleep(0.2)
    raise SystemExit(f"never: {what}; the last answer: {LAST[0]}")

def network(delay_ms):
    for who in "ab":
        sp.run(["ip", "netns", "exec", who, "tc", "qdisc", "del", "dev", "v" + who, "root"], capture_output=True)
        sh("ip", "netns", "exec", who, "tc", "qdisc", "add", "dev", "v" + who, "root", "netem", "rate", "1gbit", "delay", f"{delay_ms / 2}ms", "limit", "20000")

def send(paths, count, to, inbox):
    """Seconds until the last one has its final name, and until the sender calls it done."""
    sp.run(["rm", "-rf", inbox]); Path(inbox).mkdir(parents=True)
    start = time.monotonic()
    p = sp.Popen(["ip", "netns", "exec", "a", BIN / "deskweave", "send", to, *paths], env=env("a"), stdout=sp.PIPE, stderr=sp.STDOUT, text=True)
    here = lambda: sum(not n.startswith(".") for n in os.listdir(inbox))
    while here() < count:
        if time.monotonic() - start > 600: raise SystemExit("too slow")
        time.sleep(0.005)
    arrived = time.monotonic() - start
    out = p.communicate(timeout=60)[0]
    if p.returncode: raise SystemExit(out)
    return arrived, time.monotonic() - start

def main():
    sp.run(["rm", "-rf", ROOT])
    for who in "ab": sp.run(["ip", "netns", "del", who], capture_output=True)
    for who in "ab": sh("ip", "netns", "add", who)
    sh("ip", "link", "add", "va", "netns", "a", "type", "veth", "peer", "name", "vb", "netns", "b")
    for who in "ab":
        sh("ip", "-n", who, "addr", "add", IP[who] + "/24", "dev", "v" + who)
        for dev in ("lo", "v" + who): sh("ip", "-n", who, "link", "set", dev, "up")
    services = [sp.Popen(["ip", "netns", "exec", who, BIN / "deskweaved"], env=env(who), stdout=open(ROOT / f"{who}.log", "w"), stderr=sp.STDOUT) for who in "ab"]
    try:
        run()
    finally:
        for s in services: s.terminate(); s.wait()
        for who in "ab": print(who, "log:", (ROOT / f"{who}.log").read_text()[-600:]); sp.run(["ip", "netns", "del", who])

def linked():
    r = cli("a", "connect", IP["b"] + ":1716", ok=False)
    return r.returncode == 0 or "already connected" in r.stderr

def run():
    ids = {}
    for who in "ab":
        ready = lambda: re.search(r"ready .* device=(\w+)", (ROOT / f"{who}.log").read_text())
        until("start", ready)
        ids[who] = ready()[1]
    until("a link", linked)
    until("the question", lambda: cli("a", "pair", ids["b"], ok=False).returncode == 0)
    until("the yes", lambda: cli("b", "accept", ids["a"], ok=False).returncode == 0)
    for who, other in ("ab", "ba"): until("a right", lambda: cli(who, "allow", ids[other], "files", ok=False).returncode == 0)
    inbox, out = ROOT / "inbox", ROOT / "out"
    inbox.mkdir()
    cli("b", "files", "folder", str(inbox))
    for i in range(SMALL):
        for p in (out / "files" / f"f{i}", out / "folders" / f"d{i}" / "f"):
            p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(os.urandom(10_000))
    big = os.urandom(1 << 20) * 1024
    for p in (out / "big" / "film", out / "bigfolder" / "d" / "film"):
        p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(big)
    del big
    kinds = {k: sorted(map(str, (out / k).iterdir())) for k in os.environ.get("KINDS", "files,folders,big,bigfolder").split(",")}
    time.sleep(3)  # each right gives a new link
    until("a link with the rights", linked)
    for delay in (0, 5):
        network(delay)
        took = {k: [] for k in kinds}
        for _ in range(TIMES):  # in turns
            for k, paths in kinds.items(): took[k].append(send(paths, len(paths), ids["b"], str(inbox)))
        for k, t in took.items():
            here, done = zip(*t)
            print("RESULT each", k, delay, " ".join(f"{x:.2f}" for x in here), flush=True); print(f"RESULT delay {delay} ms, {k:9}: arrived {statistics.median(here):.2f} s ({min(here):.2f} to {max(here):.2f}), sender done {statistics.median(done):.2f} s", flush=True)

main()
