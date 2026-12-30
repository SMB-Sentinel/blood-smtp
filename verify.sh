#!/bin/sh
set -eu
cd "$(dirname "$0")"
blood version
blood check
blood test --engine vm
blood test --engine native --release
blood test --engine vm --fuzz 1000 -k 'whatever a server' -k 'parsing arbitrary'
blood build smtp.example.main --release -o send
if [ "${1:-}" = "--bench" ]; then
    cargo build --locked --release --manifest-path bench/Cargo.toml
fi
python3 tests/local.py "$@"
