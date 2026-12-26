"""Plants one mistake after the other and runs the test that should see it."""
import subprocess as sp, os
C='crates/deskweave/src/'
NET=dict(os.environ, DESKWEAVE_TEST_NETCHANGE='1'); CLIP=dict(os.environ, DESKWEAVE_TEST_CLIPBOARD='x11')
M=[
('asked for ever',C+'daemon.rs','registry.borrow().ask_links(link::QUIET);','','--test network containers',NET),
('containers count',C+'netwatch.rs','name == "lo" || crate::netif::is_virtual(name)','name == "lo"','--test network containers',NET),
('its own end is a break',C+'link.rs','io::ErrorKind::UnexpectedEof => End::Theirs','io::ErrorKind::UnexpectedEof => End::Broken','--test allow goes_first',None),
('its own goodbye is a break',C+'link.rs','Ok(ReadLine::Eof) => return End::Theirs','Ok(ReadLine::Eof) => return End::Broken','--test allow goes_first',None),
('storm',C+'app.rs','(is_broken && has_lived)','(is_broken || is_broken && has_lived)','--test allow storm',None),
('names it',C+'app.rs','            version,\n            false,\n','            version,\n            true,\n','--test allow whom_it_is_for',None),
('no call after a copy',C+'clipboard/controller.rs','link_ctx.registry.borrow().want_for_copy();','','--test clipboard missing_computer',CLIP),
('no call for a file',C+'files/send.rs','registry.want(|missing| missing.device_id == *device);','','--test watch missing_device',None),
('copy calls phones',C+'devices.rs','COMPUTERS.contains(&device.device_type.as_str())','true','--lib a_copy_calls',None),
('both give way',C+'link.rs','(false, true) => false,','(false, true) => true,','--lib of_two_calls',None),
]
import sys
for name,p,a,b,test,env in M:
    if len(sys.argv)>1 and not any(w in name for w in sys.argv[1:]): continue
    s=open(p).read(); n=s.count(a)
    if not n: print('MUT', name, 'NOT PLANTED', flush=True); continue
    open(p,'w').write(s.replace(a,b))
    cmd=f'cargo test -p deskweave --locked {test}'
    if env is CLIP: cmd='xvfb-run -a '+cmd
    r=sp.run(cmd,shell=True,capture_output=True,text=True,env=env or os.environ); open(p,'w').write(s)
    out=r.stdout+r.stderr
    kind='does not compile' if 'could not compile' in out else 'LIVES' if r.returncode==0 else 'found'
    print('MUT', name, kind, [l for l in out.splitlines() if 'panicked' in l or 'test result' in l and ' 0 passed; 0 failed' not in l][:2], flush=True)
