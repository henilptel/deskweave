set -euo pipefail
own=(--config "profile.release.package.deskweave.opt-level='z'" --config "profile.release.package.deskweave-core.opt-level='z'")
cargo build --release --locked; mkdir plain small; cp target/release/deskweave{,d} plain/
cargo build --release --locked "${own[@]}"; cp target/release/deskweave{,d} small/
wc -c plain/* small/*
for i in 1 2 3 4 5 6; do for v in plain small; do
  bash speed.sh $PWD/$v/deskweaved $PWD/$v/deskweave | sed "s/^/RESULT $v /" || echo "RESULT $v speed failed"
  bash speed-mouse.sh $PWD/$v/deskweaved $PWD/$v/deskweave | grep "^mouse:" | sed "s/^/RESULT $v /" || echo "RESULT $v mouse failed"
done; done
