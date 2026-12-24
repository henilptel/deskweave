# plant.py <group>: plants one mistake after the other, runs the tests for being driven, and says which ones noticed it.
import os, re, subprocess, sys
W='crates/deskweave/src/kvm/windows.rs'; K='crates/deskweave/src/kvm/windows_keys.rs'; R='crates/deskweave/src/kvm/receiver.rs'; M='crates/deskweave/src/kvm/mod.rs'
V='crates/deskweave/src/kvm/service.rs'
# The last word: 'lib' for the tests beside the code, else those of the real desktop.
P=[
('rest: a task for each tap',W,'if task.as_ref().is_none_or(JoinHandle::is_finished) {','if task.is_none() || HELD.with_borrow(Vec::len) == 1 {','lib'),
('rest: no task after the first',W,'if task.as_ref().is_none_or(JoinHandle::is_finished) {','if task.is_none() {','lib'),
('rest: a key held here counts as ours',W,'can.map(|number| forget(number) || !is_down(number))','can.map(|number| forget(number) || !is_down(number) || number != 0)'),
('rest: what waits does not count as ours',W,'can.map(|number| forget(number) || !is_down(number))','can.map(|number| { forget(number); !is_down(number) })'),
]
g=int(sys.argv[1]); n=int(sys.argv[2])
for name,f,a,b,*lib in [p for p in P if os.environ.get('ONLY','') in p[0]][g::n]:
    s=open(f,encoding='utf8',newline='').read().replace('\r\n','\n'); c=s.count(a)
    if c<1 or (c>1 and name!='no mark'): print(f'PLANT | {name} | NOT PLANTED: {c} places',flush=True); continue
    if '--check' in sys.argv: print(f'PLANT | {name} | fits'); continue
    open(f,'w',encoding='utf8',newline='').write(s.replace(a,b))
    try:
        r=subprocess.run(['cargo','test','-p','deskweave','--locked','--no-default-features','--features',os.environ['WINDOWS_FEATURES'],*(['--lib','--','kvm::windows'] if lib else ['--test','kvm','--','--test-threads=1'])],capture_output=True,text=True,encoding='utf8',errors='replace',timeout=600)
        o=r.stdout+r.stderr
        failed=re.findall(r'^test (?:by_windows|kvm)::(\S+) \.\.\. FAILED',o,re.M); ran='test result:' in o
        print(f'PLANT | {name} | '+('NOTICED by '+', '.join(failed) if failed else 'NOT NOTICED' if ran else 'DID NOT BUILD '+'\n'.join(re.findall(r'^error.*(?:\n.*){0,5}',o,re.M)[:2])),flush=True)
        for l in re.findall(r"panicked at .*(?:\n.*){1,3}",o)[:3]: print('   ',l.replace('\n',' '),flush=True)
    except subprocess.TimeoutExpired: print(f'PLANT | {name} | hung for 10 minutes',flush=True)
    if os.name=='nt': # what a failed test left down would let the next one fail
        import ctypes; u=ctypes.windll.user32; u.BlockInput(0); u.SwapMouseButton(0)
        for k in (0xA0,0xA1,0x10,0x41,0xA2,0xA3,0x11,0xA4,0xA5,0x12): u.keybd_event(k,0,2,0)
        for b in (4,16,64): u.mouse_event(b,0,0,0,0)
    subprocess.run(['git','checkout','-q','--','crates'],check=True)
