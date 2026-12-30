# SMTP for Blood 0.0.27

Send a plain text message, HTML, or both with binary attachments. The SMTP conversation and MIME encoder are Blood. The runnable Linux example selects Blood's OpenSSL 3 TLS backend. No mail service account is needed for the tests.

**[Watch the 6-minute walkthrough on YouTube](https://youtu.be/_BggrgK0d7Y)** · [Live SMTP demo](https://youtu.be/_BggrgK0d7Y?t=153) · [Benchmark results](https://youtu.be/_BggrgK0d7Y?t=307)

See what happens when the server accepts an email and disconnects before replying to `QUIT`, and why retrying can send a duplicate.

This is a repair of [Miskoto/blood-smtp at 2429d7e](https://github.com/Miskoto/blood-smtp/tree/2429d7edb4dd4297fc7432cc19d748004931c6c6), under its included MIT license. I chose it for its existing protocol tests, support for both TLS modes and separation of message construction from socket I/O. The earlier lock targeted 0.0.25. The changes here update the TLS wiring, handle handshake startup failures, support private CAs, preserve acceptance after a lost QUIT reply and replace the external probes with a runnable sender and local verification.

## Run from a fresh checkout

Use Linux x86-64 with [Blood v0.0.27](https://github.com/anomalyco/blood/releases/tag/v0.0.27), Git, Clang, OpenSSL 3 with development headers, and Python 3.12. On Debian install git, clang, build-essential, libssl-dev, openssl, ca-certificates and python3. Extract the entire Blood release together and put its directory on PATH. The first build needs access to GitHub for packages pinned in package.lock. Only the optional comparison needs Rust and Cargo.

~~~sh
blood version
blood check
blood build smtp.example.main --release -o send
python3 tests/local.py
~~~

Or run `./verify.sh` for both unit test engines, fuzz tests, the release build and local delivery. Use `./verify.sh --bench` to include lettre. Adding `--save` replaces results/mixed.eml with a new capture. All test recipients are fictitious. The Python server binds only to 127.0.0.1, creates disposable certificates and clears inherited SMTP and mail settings for each client.

## Use the compiled example

[example/main.blood](example/main.blood) is the complete executable. These commands send to your configured submission server. Replace the example addresses, set SMTP_USER and inject SMTP_PASSWORD through your secret manager for authenticated submission. With SMTP_USER unset, the example skips AUTH.

~~~sh
export SMTP_HOST=smtp.example.org MAIL_FROM=me@example.org MAIL_TO=you@example.org
SMTP_PORT=587 SMTP_MODE=starttls MAIL_KIND=plain ./send
SMTP_PORT=465 SMTP_MODE=implicit MAIL_KIND=html ./send
MAIL_KIND=mixed ./send
MAIL_KIND=plain MAIL_FILE=./report.pdf MAIL_FILENAME=report.pdf ./send
~~~

Defaults are localhost, port 587 and required STARTTLS. Only the exact value `implicit` selects TLS from the first byte. Set both port and mode for port 465. System roots are the default. For a private CA, set `SMTP_CA_PEM` to the trusted PEM contents, e.g. `export SMTP_CA_PEM="$(cat ./ca.pem)"`. This replaces system roots and retains hostname checks. Never take the trust bundle from an untrusted sender.

The example uses a fixed subject and sample bodies. Mixed mode includes two small demonstration files. MAIL_FILE appends one real file (8 MiB cap, application/octet-stream). Change the text, HTML, subject, HELO name and attachments in the source for your app. Escape any user input inserted into HTML. The example prints a report to stderr and exits unsuccessfully on failure.

## Integrate into a Blood project

1. Copy the smtp directory, including net, and add "smtp" and "smtp/net" to the workspace members as in [workspace.blood](workspace.blood). Keep the two package names. Use [example/package.blood](example/package.blood) as the executable manifest template, preserving your own name and entry. Copy the dependency entries and grant the capabilities your app uses. The OpenSSL edge explicitly opts into native code with allow_ffi. Run `blood pkg lock` in a new workspace and inspect the resulting pins.
2. Provide `std.sys.Host, tls.openssl.Sys, tls.openssl.Live` at main. If wrapping send in a helper, copy the needs list from [smtp/net/send.blood](smtp/net/send.blood) and propagate `fails { smtp.Error }`. Message construction alone only needs the smtp package.
3. Inside that scope, use this pattern. Supply a fresh random id and current Unix seconds on every new message. Use the same id when tracking a retry.

~~~blood
let msg = smtp.Message {
    from: smtp.Address.named("Reports", "reports@example.org"),
    to: [smtp.Address.new("reader@example.org")],
    subject: "Daily report",
    text: "See attached.",
    html: "<p>See attached.</p>",
    date: std.sys.Clock.wall().ns.to_u64() / 1_000_000_000,
    id: std.enc.hex_str(std.sys.Random.bytes(16)?),
    attachments: [smtp.Attachment {
        filename: "report.csv",
        content_type: "text/csv",
        data: std.bytes.of_str("day,total\r\nMon,12\r\n"),
    }],
}
let env = smtp.Envelope.from_message(msg)?
let cfg = smtp.Config { helo_name: "app.example.org", tls: .StartTls }
let report = smtp.net.send(smtp.net.Server { host: "smtp.example.org" }, cfg, env)?
~~~

For authenticated delivery set `cfg.auth = .Some(smtp.Credentials { user, password })` before sending. See the executable for environment lookup and handling std.os.Errno from secure randomness. Omit html or text for one body format. Add cc and bcc as vectors of addresses. Envelope.from_message includes Bcc recipients while keeping them out of headers. Use msg.render()? for raw RFC message bytes. The client handles SMTP dot escaping automatically.

## Delivery semantics and limits

- Inspect report.accepted and report.refused separately. Partial success is possible. Retry only eligible refused recipients. A final 250 after DATA means the server took responsibility. A disconnect before that reply can leave the outcome unknown. Blind retries risk duplicates.
- Branch on error.kind, stage and code. A 4xx reply generally invites a delayed retry. Fix 5xx errors or configuration first. Avoid logging credentials, message contents or untrusted server detail.
- TLS 1.3, IPv4, one connection per message, AUTH PLAIN or LOGIN. The core also supports explicit plaintext for testing and refuses credentials in that mode. No SMTPUTF8 addresses, OAuth or connection pooling. Messages are buffered in memory. The 30-second timeout is a polling and connection budget. Blocking DNS can exceed it.
- Blood and its TLS integration are pre-alpha. The example calls native OpenSSL through Blood's Linux C shim. Review before use with sensitive data. This project does not establish production readiness, inbox delivery or compatibility with any public provider.

See [test results](RESULTS.md) and [build log](BUILD-LOG.md).
