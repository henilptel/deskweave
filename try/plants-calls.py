import subprocess
P=[
("link","the place is kept after the certificate","(!is_paired).then_some(place)","Some(place).filter(|_| !is_paired || true)"),
("link","the wait before TLS","    let stream = reader.into_inner();\n    let connector","    if is_elsewhere && other_call_wins(&ctx, &device_id).await { return; }\n    let stream = reader.into_inner();\n    let connector"),
("daemon","NOTHING","if is_limited {","if is_limited {"),
]
for f,name,a,b in P:
    p=f"crates/deskweave/src/{f}.rs"; s=open(p).read(); assert s.count(a)==1,name
    open(p,"w").write(s.replace(a,b)); res=[]
    for _ in range(4):
        r=subprocess.run(["cargo","test","-q","-p","deskweave","--test","attacks"],capture_output=True,text=True); out=r.stdout+r.stderr
        res.append("NOT BUILT" if "could not compile" in out else sorted({l.split("'")[1] for l in out.split("\n") if l.startswith("thread '") and "panicked" in l}) or "all pass")
    print("PLANT",name,"|",res,flush=True); open(p,"w").write(s)
