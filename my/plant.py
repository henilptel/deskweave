import sys
f="crates/deskweave/src/kvm/edge_portal.rs"
last="            right.retain(|barrier| Some(barrier.1.0) == last);\n"
P={"head":[],
"one":[("const COPIES: usize = 64;","const COPIES: usize = 1;")],
"all":[(last,"            let _ = last;\n")],
"min":[("map(|barrier| barrier.1.0).max();","map(|barrier| barrier.1.0).min();")],
"y":[("Some(barrier.1.0) == last","Some(barrier.1.2) == last && barrier.1.1 == 0")],
"plasma":[("        if self.own == GNOME {\n            let mut right","        if !self.own.is_empty() {\n            let mut right")]}
for a,b in P[sys.argv[1]]:
    s=open(f).read(); assert s.count(a)==1,(a,s.count(a)); open(f,"w").write(s.replace(a,b))
