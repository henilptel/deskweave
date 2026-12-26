"""This Windows (A) and a Windows container (B): how long until they are connected again."""
import ctypes, json, os, random, re, subprocess as sp, sys, threading, time
SETS, REPS = sys.argv[1].split(','), int(sys.argv[2])
BIN = os.path.abspath('bin'); ROOT = r'C:\rig'
def sh(c, ok=False, t=120):
    r = sp.run(c, capture_output=True, text=True, timeout=t, errors='replace', shell=isinstance(c, str))
    if r.returncode and not ok: raise RuntimeError(f'{c}: {r.stdout[-400:]} {r.stderr[-600:]}')
    return r.stdout
def ps(c, ok=False): return sh(['powershell', '-NoProfile', '-Command', c], ok)
def env(d): return {'DESKWEAVE_CONFIG_DIR': d + r'\c', 'DESKWEAVE_DATA_DIR': d + r'\d', 'DESKWEAVE_RUNTIME_DIR': d + r'\r', 'DESKWEAVE_LOG': 'debug'}
class Side:
    def __init__(s, n): s.n = n; s.dir = f'{ROOT}\\{n}'; s.log = s.dir + r'\log.txt'
    def run(s, c, ok=True): return sh(c if s.n == 'a' else 'docker exec bb ' + c, ok)
    def start(s):
        if s.n == 'a': s.p = sp.Popen([BIN + r'\deskweaved.exe'], env={**os.environ, **env(s.dir)}, stdout=sp.DEVNULL, stderr=sp.PIPE, stdin=sp.DEVNULL); threading.Thread(target=s.pump, args=(s.p,), daemon=True).start()
        else: sh(['docker', 'exec', '-d', 'bb', 'cmd', '/c', r'C:\rig\bin\deskweaved.exe 2>> C:\rig\b\log.txt'])
    def pump(s, p):
        f = open(s.log, 'a', errors='replace')
        for l in p.stderr: f.write(f'{time.time() % 100000:.2f} ' + l.decode(errors='replace').rstrip() + '\n'); f.flush()
    def cli(s, *a):
        if s.n == 'a': r = sp.run([BIN + r'\deskweave.exe', *a], env={**os.environ, **env(s.dir)}, capture_output=True, text=True, errors='replace')
        else: r = sp.run(['docker', 'exec', 'bb', r'C:\rig\bin\deskweave.exe', *a], capture_output=True, text=True, errors='replace')
        return r.stdout + r.stderr
    def text(s): return open(s.log, errors='replace').read() if os.path.exists(s.log) else ''
    def conns(s): return {(m[1], m[2]) for m in re.finditer(r'TCP\s+(\S+)\s+(\S+)\s+ESTABLISHED', s.run('netstat -n -p tcp')) if ':1716' in m[0]}
    def ip(s):
        o = s.run('ipconfig'); return [x for x in re.findall(r'IPv4[^:]*: ([\d.]+)', o) if x.split('.')[:2] == NET]
    def pid(s):
        me = {a.p.pid}; o = sh('tasklist /fi "imagename eq deskweaved.exe" /fo csv /nh', True)
        return next(int(x) for x in re.findall(r'"deskweaved.exe","(\d+)"', o) if (int(x) in me) == (s.n == 'a'))
def say(**k): print(json.dumps(k), flush=True); OUT.append(k)
OUT = []
ps('Set-NetFirewallProfile -All -Enabled False')
sh('net start docker', True); time.sleep(5)
print(sh('docker images'), ps('Get-NetAdapter | Format-Table Name,Status; Get-NetIPAddress -AddressFamily IPv4 | Format-Table InterfaceAlias,IPAddress,PrefixLength'))
for x in 'ab':
    for y in 'cdr': os.makedirs(f'{ROOT}\\{x}\\{y}')
    open(f'{ROOT}\\{x}\\c\\config.json', 'w').write(json.dumps({'deviceName': x, 'icon': False}))
sh(f'xcopy /e /i /q {BIN} {ROOT}\\bin')
IMAGE = next(iter(re.findall(r'(mcr\S*servercore)\s+(\S*2025\S*)', sh('docker images'))), ('mcr.microsoft.com/windows/servercore', 'ltsc2025'))
e = ' '.join(f'-e {k}={v}' for k, v in env(r'C:\w').items())
sh(f'docker run -d --name bb --isolation process --user ContainerAdministrator -v {ROOT}:C:\\rig {e} {":".join(IMAGE)} ping -t localhost', t=900)
alias = ps("(Get-NetAdapter | ? Name -like 'vEthernet*nat*').Name").strip()
ps(f"Rename-NetAdapter -Name '{alias}' -NewName lan")
gate = ps("(Get-NetIPAddress -InterfaceAlias lan -AddressFamily IPv4).IPAddress").strip(); NET = gate.split('.')[:2]; HOST = [gate]
pre = ps("(Get-NetIPAddress -InterfaceAlias lan -AddressFamily IPv4).PrefixLength").strip()
print('host', gate, pre); sh(['docker', 'exec', 'bb', 'powershell', '-NoProfile', '-Command', "Get-NetAdapter | Rename-NetAdapter -NewName lan"], True); print(sh('docker exec bb ipconfig', True))
a, b = Side('a'), Side('b')
sh(['docker', 'exec', 'bb', 'cmd', '/c', r'mkdir C:\w\c C:\w\d C:\w\r && type C:\rig\b\c\config.json > C:\w\c\config.json'])
a.start(); time.sleep(2); b.start(); time.sleep(6)
print(b.text()[-600:]); ids = [re.search(r'device=([\w-]+)', s.text()).group(1) for s in (a, b)]
def linked(): return {c for c in a.conns() if c[::-1] in b.conns() and c[0].split(':')[0] in HOST}
def ping():
    ok = []
    for x, y, i in ((a, b, ids[1]), (b, a, ids[0])):
        n = y.text().count('ping from'); x.cli('ping', i); end = time.time() + 3
        while time.time() < end and y.text().count('ping from') == n: time.sleep(0.05)
        ok.append(y.text().count('ping from') > n)
    return all(ok)
o = a.cli('pair', ids[1]); code = re.search(r'\b([0-9A-F]{8})\b', o)
if not code: print(o, a.cli('devices'), a.text()[-1500:], b.text()[-1500:]); sys.exit(1)
b.cli('accept', code[1]); time.sleep(3); print('paired', ping())
nt = ctypes.WinDLL('ntdll'); k32 = ctypes.WinDLL('kernel32')
def suspend(pid, on):
    h = k32.OpenProcess(0x1F0FFF, False, pid); (nt.NtSuspendProcess if on else nt.NtResumeProcess)(ctypes.c_void_p(h)); k32.CloseHandle(ctypes.c_void_p(h))
def silent(on):
    if on: ps("Set-NetFirewallProfile -All -Enabled True; New-NetFirewallRule -Name q1 -DisplayName q1 -Direction Inbound -Action Block -InterfaceAlias lan | Out-Null; New-NetFirewallRule -Name q2 -DisplayName q2 -Direction Outbound -Action Block -InterfaceAlias lan | Out-Null")
    else: ps("Set-NetFirewallProfile -All -Enabled False; Remove-NetFirewallRule -Name q1; Remove-NetFirewallRule -Name q2")
def trial(name):
    kind, *q = name.split('.'); secs = float(q[0]) if q else 0
    end = time.time() + 240
    while not (linked() and ping()):
        if time.time() > end:
            say(name=name, error='no link before'); sh('taskkill /f /im deskweaved.exe', True); a.start(); b.start(); return
        time.sleep(1)
    time.sleep(random.uniform(5, 35))
    if kind in ('other', 'this'):
        pid = (b if kind == 'other' else a).pid(); silent(True); suspend(pid, True); time.sleep(secs); suspend(pid, False); silent(False)
    elif kind == 'silent': silent(True); time.sleep(secs); silent(False)
    elif kind == 'wifi': ps('Disable-NetAdapter lan -Confirm:$false'); time.sleep(secs); ps('Enable-NetAdapter lan'); 
    elif kind == 'newaddr':
        new = '.'.join(NET + [gate.split('.')[2], str(random.randint(100, 250))])
        ps(f'Remove-NetIPAddress -IPAddress {HOST[0]} -Confirm:$false; Start-Sleep {secs}; New-NetIPAddress -InterfaceAlias lan -IPAddress {new} -PrefixLength {pre} | Out-Null'); HOST[0] = new
    elif kind == 'kill': sh(f'taskkill /f /pid {b.pid()}'); time.sleep(secs); b.start()
    elif kind == 'killthis': a.p.kill(); time.sleep(secs); a.start()
    t0 = time.time(); print('T0', round(t0 % 100000, 2))
    if kind in ('wifi', 'newaddr'): # Windows looks first whether somebody else has it
        while HOST[0] not in ps("(Get-NetIPAddress -InterfaceAlias lan -AddressFamily IPv4 -AddressState Preferred).IPAddress", True): time.sleep(0.1)
        print('usable after', round(time.time() - t0, 1)); t0 = time.time()
    first, bad = {}, 0
    while time.time() < t0 + 200:
        now = time.time(); first = {c: first.get(c, now) for c in linked()}
        for c, at in list(first.items()):
            if time.time() - at > 1.5:
                if ping(): say(name=name, s=round(max(0, at - t0), 1), bad=bad); return
                bad += 1; first[c] = time.time()
        time.sleep(0.2)
    say(name=name, s=None, bad=bad)
    print(a.run('netstat -n -p tcp'), b.run('netstat -n -p tcp'), ps('Get-NetFirewallRule -Name q1,q2 | Format-List Name', True))
jobs = SETS * REPS; random.shuffle(jobs)
for j in jobs:
    try: trial(j)
    except Exception as x: say(name=j, error=repr(x)[:500])
for n in SETS:
    r = [x for x in OUT if x['name'] == n]; v = sorted(x['s'] for x in r if x.get('s') is not None)
    print('@@', n, 'n', len(r), 'never', sum(x.get('s') is None for x in r), *(['min', v[0], 'median', v[len(v)//2], 'max', v[-1]] if v else []))
sh('taskkill /f /im deskweaved.exe', True); sh('docker rm -f bb', True)
