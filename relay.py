# relay.py <port of the view> <Mbit/s> <ms one way> <ms more at most> <lost of 100> <KB that may wait>: says its own port, then a line that behaves like that
import socket,sys,time,threading,heapq,random
v,rate,way,wob,loss,room=int(sys.argv[1]),*map(float,sys.argv[2:7]); rate*=125000; way/=1e3; wob/=1e3; room*=1000
def bind():
    s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.bind(('127.0.0.1',0))
    for o in (socket.SO_RCVBUF,socket.SO_SNDBUF): s.setsockopt(socket.SOL_SOCKET,o,4<<20)
    return s
front,back=bind(),bind(); caller=[None]; n=[0,0]
print(front.getsockname()[1],flush=True)
def pipe(come,go,to,first):
    q=[]; c=threading.Condition(); free=[0.0]; last=[0.0]
    def out():
        while True:
            with c:
                while not q: c.wait()
                at,_,d=q[0]
            w=at-time.perf_counter()
            if w>0: time.sleep(min(w,.002)); continue
            with c: heapq.heappop(q)
            t=to()
            try: t and go.sendto(d,t)
            except OSError: pass
    threading.Thread(target=out,daemon=True).start(); k=0
    while True:
        try: d,a=come.recvfrom(2048)
        except OSError: continue
        if first: caller[0]=a
        now=time.perf_counter(); n[0]+=1; waits=max(0,free[0]-now)
        if waits*rate>room or random.random()*100<loss: n[1]+=1; continue
        free[0]=max(free[0],now)+(len(d)+28)/rate; k+=1
        last[0]=max(last[0],free[0]+way+random.random()*wob)
        with c: heapq.heappush(q,(last[0],k,d)); c.notify()
threading.Thread(target=pipe,args=(back,front,lambda:caller[0],False),daemon=True).start()
threading.Thread(target=pipe,args=(front,back,lambda:('127.0.0.1',v),True),daemon=True).start()
sys.stdin.read(); print(f"relay: {n[0]} packets, lost {100*n[1]/max(1,n[0]):.1f}%",file=sys.stderr,flush=True)
