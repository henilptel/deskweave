#!/usr/bin/env bash
# try-rust.sh compare <version>... | variants <version>
set -euo pipefail
say() { echo "RESULT $*"; echo "- $*" >> "$GITHUB_STEP_SUMMARY"; }
size() { wc -c < "$1" | tr -d '[:space:]'; }
x=""; [[ "$RUNNER_OS" == Windows ]] && x=.exe
service=(); [[ "$RUNNER_OS" == Windows ]] && service=(-p deskweave --no-default-features --features "$WINDOWS_FEATURES")
timed() {  # timed <label> <command...>
  local label="$1" start=$SECONDS; shift
  "$@" > build.log 2>&1 || { tail -n 60 build.log; say "$label FAILED"; return 1; }
  say "$label: $((SECONDS - start)) s"
}
budget() {  # budget <label> <args...>
  local label="$1"; shift
  if [[ "$RUNNER_OS" == Windows ]]; then
    env -u GITHUB_STEP_SUMMARY pwsh -File scripts/budget.ps1 "$(cygpath -w "$1")" > budget.log 2>&1 || say "$label budget: exit code not 0"
    tail -n 40 budget.log | while read -r line; do say "$label $line"; done
    return 0
  fi
  env -u GITHUB_STEP_SUMMARY scripts/budget.sh "$@" > budget.log 2>&1 || say "$label budget: exit code not 0"
  grep '^|' budget.log | grep -iE 'memory|OVER|size' | while read -r line; do say "$label $line"; done
}
sizes() { local label="$1" f; shift; for f; do say "$label $(basename "$f"): $(size "$f") bytes, own paths: $(grep -aoE "$MINE" "$f" | wc -l | tr -d ' ')"; done; }
MINE='/home/runner|/Users/runner|[A-Z]:.(Users|a).[A-Za-z]+'
cargo fetch --locked
mode="$1"; shift
if [[ "$mode" == compare ]]; then
  for v; do rustup toolchain install "$v" --profile minimal -c rustfmt -c clippy > /dev/null 2>&1; done
  for v; do
    export RUSTUP_TOOLCHAIN="$v" CARGO_TARGET_DIR="$PWD/target-$v"; t="$CARGO_TARGET_DIR"
    timed "$v service, release" cargo build --release --locked "${service[@]+"${service[@]}"}"
    sizes "$v" "$t/release/deskweaved$x" "$t/release/deskweave$x"
    [[ -f "$t/release/deskweave-icon" ]] && sizes "$v" "$t/release/deskweave-icon"
    budget "$v" "$t/release"; budget "$v again" "$t/release"
    look=(); [[ "$RUNNER_OS" == Linux ]] && look=(--example look)
    timed "$v app, window" cargo build -p deskweave-ui --bins "${look[@]+"${look[@]}"}" --profile window --locked
    sizes "$v" "$t/window/deskweave-ui$x"
    if [[ "$RUNNER_OS" == Linux ]]; then
      cp "$t"/release/{deskweave,deskweaved} "$t/window/"; budget "$v app" "$t/window" window
      timed "$v smallest, release" cargo build -p deskweave --release --locked --no-default-features
      sizes "$v smallest" "$t/release/deskweaved" "$t/release/deskweave"; budget "$v smallest" "$t/release" minimal
      timed "$v tests of the service, build" cargo test --locked --no-run
    fi
    timed "$v clippy" cargo clippy --all-targets --locked "${service[@]+"${service[@]}"}" -- -D warnings || true
    if [[ "$RUNNER_OS" == Linux ]]; then timed "$v clippy of the app" cargo clippy -p deskweave-ui --all-targets --locked -- -D warnings || true; fi
    rm -rf "$t"
  done
else
  export RUSTUP_TOOLCHAIN="$1" CARGO_TARGET_DIR="$PWD/target-v"; t="$CARGO_TARGET_DIR"
  rustup toolchain install "$1" --profile minimal > /dev/null 2>&1
  one() {
    local n="$1"; shift
    cargo build --release --locked "${service[@]+"${service[@]}"}" "$@"; sizes "$n" "$t/release/deskweaved$x" "$t/release/deskweave$x"; budget "$n" "$t/release"
    cargo build -p deskweave-ui --bins --profile window --locked "$@"; sizes "$n" "$t/window/deskweave-ui$x"
    [[ "$RUNNER_OS" == Linux ]] || return 0
    cargo build -p deskweave --release --locked --no-default-features "$@"; sizes "$n smallest" "$t/release/deskweaved"
  }
  p=profile.release
  one plain
  one trim-paths --config "$p.trim-paths='object'"
  one small-own --config "$p.package.deskweave.opt-level='z'" --config "$p.package.deskweave-core.opt-level='z'" --config "profile.window.package.deskweave-ui.opt-level='z'"
fi
