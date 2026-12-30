# Blood SMTP verification

These measurements cover the original 28 tests. The current branch also passes a 29th regression test for disconnection around the final 250 reply.

[Full command output and raw samples](results/run.txt) · [Captured email](results/mixed.eml) · [Server and assertions](tests/local.py) · [Rust source](bench/src/main.rs)

Ran `./verify.sh --bench --save` on Debian 13 x86-64, Blood 0.0.27 (#b574eb11), Clang 19.1.7, OpenSSL 3.5.7, Python 3.12.14, rustc 1.101.0 and lettre 0.11.27. Both release builds succeeded.

| Check | Outcome |
|---|---|
| Blood check | Passed |
| Blood VM | 28/28 passed |
| Native release | Same 28/28 passed |
| Fuzzing in the VM | 1,000 arbitrary replies and 1,000 server conversations passed |
| Loopback SMTP | 5 accepted messages and 7 expected failures passed |
| Benchmark | Both clients passed all 128 sends including warmups |

The inherited tests cover the SMTP state machine, AUTH LOGIN and PLAIN, split replies, address and header injection, SIZE, partial acceptance, Bcc privacy, MIME encodings and line endings. Fuzzing checks that arbitrary replies do not crash the parser and that the client never sends a password before TLS.

## What the server saw

The test harness generates a private CA and a certificate for localhost. It uses a real TCP listener and Python's TLS server. It checks the envelope, credentials and command order. It removes SMTP dot escaping and parses the received bytes with Python's email parser. The saved message is the server's copy after this step.

- STARTTLS plain text, implicit TLS HTML, and STARTTLS with plain text and HTML inside a mixed message all passed. The server checked both decoded alternatives and both files, including bytes 0 and 255.
- A separate 262,144-byte file named données.bin arrived intact. A final test withheld the QUIT reply after the server accepted DATA. The client retained the acceptance.
- Missing STARTTLS, a certificate for elsewhere.test, an unrelated CA, and the disposable CA absent from system roots all stopped before AUTH. A 535 stopped before MAIL, a 550 before DATA, and a 451 after DATA propagated as failure.

The server never forwards messages. No provider account or public inbox was used.

## Single-message latency

Milliseconds from starting a client process to its exit. Lower is faster.

| Payload | Blood median | lettre median | Blood p95 | lettre p95 |
|---|---:|---:|---:|---:|
| Plain UTF-8 | 19.26 | 47.64 | 33.56 | 82.90 |
| Two alternatives and two tiny files | 20.76 | 46.94 | 31.22 | 89.67 |

Each client gets two warmups per payload followed by 30 measurements, alternating order. The p95 is the 29th sorted sample. Each process constructs a fresh message, opens one new connection, requires STARTTLS with TLS 1.3, verifies localhost against the same private CA, authenticates with PLAIN and sends one message. The server checks the same decoded content for both clients. It parses MIME outside the timer. The wire encodings, generated headers and TLS initialization paths can differ. Both clients use OpenSSL on this host, via Blood's tls.openssl and Rust's native-tls respectively.

Blood took less time in this run. Earlier exploratory runs on the shared host had substantially lower times for both clients. Startup, library initialization, socket scheduling and machine load all count here. These numbers apply to a one-shot local command. They cannot predict pooled throughput, remote latency, large-file performance or general language speed.
