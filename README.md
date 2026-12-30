# blood-smtp

**English** · [Русский](README.ru.md)

Sending e-mail from [Blood](https://github.com/anomalyco/blood): a MIME message builder, an SMTP client, and a TCP/TLS driver for it. Pure Blood, no FFI, no `unsafe`.

| Package | Folder | What it does | Host access |
|---|---|---|---|
| `smtp` | [`smtp/`](smtp) | Builds messages and runs the SMTP conversation. It never touches a socket ("sans-I/O"). | none (`caps: []`) |
| `smtp.net` | [`smtp/net/`](smtp/net) | Connects (DNS, IPv4 TCP), switches to TLS 1.3 and drives `smtp.Client` | `Clock`, `Fs`, `Net`, `Random` |

> **Status: 0.1, pre-alpha.** TLS comes from Blood's own `pkg/tls`, which its authors mark as unaudited and not for production. The same goes for mail sent through it.

## Install

Add both packages to `package.blood`. `smtp.net` uses Blood's `tls` and `tls.io`, which need their access granted the same way Blood's `http` does:

> Blood 0.0.27 requires an explicit TLS provider. The example uses the unaudited pure Blood backend. Replace COMMIT_SHA with the full commit hash of this checkout (git rev-parse HEAD). The v0.1.0 tag predates this fix.

```blood
Package {
    name: "app"
    caps: [.Clock, .Env, .Fs, .Net, .Random, .Stdio]
    deps: [
        Dep { name: "tls", source: .Blood, caps: [.Fs] }
        Dep { name: "smtp", source: .Git { url: "https://github.com/Miskoto/blood-smtp.git", rev: "COMMIT_SHA", path: "smtp" } }
        Dep { name: "smtp.net", source: .Git { url: "https://github.com/Miskoto/blood-smtp.git", rev: "COMMIT_SHA", path: "smtp/net" }, caps: [.Clock, .Fs, .Net, .Random] }
    ]
    grants: [
        Grant { via: ["smtp.net", "tls"], caps: [.Fs] }
        Grant { via: ["smtp.net", "tls.io"], caps: [.Fs, .Net] }
    ]
}
```

Then run `blood pkg lock`. The lock file pins the exact commit.

## Send a message

```blood
namespace app

pub fn main() -> u8 {
    provide { std.sys.Host, tls.Unaudited } {
        let m = smtp.Message {
            from: smtp.Address.named("Shop", "shop@example.com"),
            to: [smtp.Address.named("Анна", "ann@example.org")],
            subject: "Ваш заказ №42",
            text: "Спасибо за заказ!",
            html: "<p>Спасибо за заказ!</p>",
            attachments: [smtp.Attachment { filename: "чек.txt", content_type: "text/plain", data: std.bytes.of_str("42") }],
            date: std.sys.Clock.wall().ns.to_u64() / 1_000_000_000,
            id: "order-42",                  // [A-Za-z0-9._-], unique per message
        }
        let cfg = smtp.Config {
            helo_name: "app.example.com",
            auth: .Some(smtp.Credentials { user: "shop@example.com", password: std.sys.Env.var("SMTP_PASSWORD") ?? "" }),
        }
        let server = smtp.net.Server { host: "smtp.example.com" }   // port 587, STARTTLS, 30 s
        try {
            let report = smtp.net.send(server, cfg, smtp.Envelope.from_message(m)?)?
            std.sys.Stdio.eprintln("queued as ${report.queued}, refused ${report.refused.len()}")
            0
        } catch {
            e => {
                std.sys.Stdio.eprintln("not sent: $e")   // e.g. "rejected by server at RCPT TO: 550 5.1.1 ..."
                1
            }
        }
    }
}
```

- **Port 587 with `tls: .StartTls`** (the default) is for mail submission. Use **465 with `.Implicit`** for TLS from the first byte. Use `.Plaintext` only for a local relay: it refuses credentials.
- `Server.timeout_ms` is one deadline for the whole delivery: DNS, connect, TLS and every reply.
- The certificate must be valid for `host`. The client checks it against the system roots, and does not let a server's IP address or another name stand in for it.
- One refused recipient does not stop the others: see `report.refused`. If all are refused, the send fails with `NoRecipients`.

## What the message builder does

- Plain text, HTML or both (`multipart/alternative`), and attachments (`multipart/mixed`).
- The output is 7-bit, CRLF only. Text goes out as quoted-printable UTF-8 and attachments as base64. Non-ASCII subjects and names become RFC 2047 words, and non-ASCII filenames use RFC 2231.
- `bcc` recipients get the message but never appear in a header.
- `headers` adds your own headers (`List-Unsubscribe`, `X-…`). The ones the builder writes itself (`From`, `Bcc`, `Subject`, …) cannot be overridden this way.

## Security

The aim is that mail code written quickly, including by an AI assistant, is safe by default.

- **No password without TLS.** `Credentials` with `.Plaintext` are refused at setup. With `.StartTls`, a server that does not offer STARTTLS, or refuses it, ends the send before anything secret is written. A fuzz test drives the client with thousands of hostile server conversations and checks that `AUTH` never comes before the TLS handshake. With the TLS check deliberately removed, the test caught it within about 4,600 cases.
- **STARTTLS injection (CVE-2011-0411).** Bytes that arrive between the server's `220` and the handshake may be injected by an attacker. The client drops the connection instead of reading them, forgets everything the server said before TLS, and sends EHLO again (RFC 3207).
- **SMTP smuggling (CVE-2023-51766).** Every CR, LF and CRLF in the data becomes CRLF, and leading dots are doubled. No message content can end DATA early on any server, so nothing can be smuggled after it.
- **Header and command injection.** Addresses must be plain `local@domain` without whitespace, controls or `<>()[],;:"\`. Line breaks in subjects, display names and extra headers are refused. The EHLO name and attachment types are checked too.
- **Hostile servers.** Replies are limited (2 KiB per line, 128 lines). Every line of a multi-line reply must carry the same code, and lines must end in CRLF. Reply parsing is fuzzed and never traps. In a Blood server a trap would kill the whole process.
- **Secrets.** The AUTH PLAIN buffer and the TLS seed are wiped after use, and errors never carry credentials.

## Other transports and tests

`smtp.Client` only says what to do next, so the same core works over any connection, or with no connection at all in tests:

```blood
let c = smtp.Client.new(cfg, env)?
loop {
    match c.next()? {
        .Send { bytes } => conn.write_all(bytes),
        .Receive => c.receive(conn.read_some()),
        .StartTls => { conn.start_tls(host); c.tls_started()? }
        .Done { report } => break report,
    }
}
```

The building blocks are public as well: `parse_reply`, `dot_stuff`, `push_quoted_printable`, `push_base64_lines`, `push_header_text`, `format_date` and `check_address`.

## Errors

`smtp.Error { kind, stage, code, detail }` prints as `kind at stage: code detail`, keeping the server's own words:

- `rejected by server at RCPT TO: 550 5.1.1 No such user`
- `TLS unavailable at EHLO: server does not offer STARTTLS`
- `TLS failed at connect: Error.Cert { fault: CertError.NameMismatch, depth: 0 }`

## Not supported yet

PIPELINING, SMTPUTF8 (non-ASCII addresses), DSN, AUTH XOAUTH2, IPv6, connection reuse for many messages, and a client certificate.

## Development

```sh
blood test --engine vm                                        # 29 tests
blood test --engine vm -k 'whatever a server' --fuzz 30s      # fuzz: no password before TLS
blood run smtp.example.main                                   # live probes, below
```

[`example/`](example) runs live checks against Gmail. They send no mail: without a login, each stops at MAIL FROM.

| Check | Expected result |
|---|---|
| 587, STARTTLS | TLS 1.3 and EHLO again, then `530 Authentication Required` |
| 465, implicit TLS | the same |
| 587, plaintext | `530 Must issue a STARTTLS command first` |
| Gmail by bare IP | `TLS failed: CertError.NameMismatch` |
| unknown host | `DnsError.NotFound` |

## License

[MIT](LICENSE), the same as Blood.
