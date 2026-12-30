"""Loopback SMTP capture and optional paired single-send timing."""
import base64
import os
from pathlib import Path
import socket
import ssl
import statistics
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from email import policy
from email.parser import BytesParser

ROOT = Path(__file__).resolve().parents[1]
CLIENTS = {"Blood": ROOT / "send", "lettre": ROOT / "bench/target/release/baseline"}
assert __debug__, "run without -O"


def certificates(folder, name):
    def openssl(*args):
        subprocess.run(["openssl", *args], cwd=folder, check=True, capture_output=True)

    def request(cn, prefix, *args):
        openssl("req", "-new", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
                "-nodes", "-keyout", prefix+".key", "-subj", "/CN="+cn, *args)

    request("local test CA", "ca", "-x509", "-days", "1", "-out", "ca.pem",
            "-addext", "basicConstraints=critical,CA:TRUE",
            "-addext", "keyUsage=critical,keyCertSign,cRLSign")
    request(name, "leaf", "-out", "leaf.csr")
    (folder/"ext").write_text(f"subjectAltName=DNS:{name}\nbasicConstraints=CA:FALSE\n"
                              "keyUsage=digitalSignature\nextendedKeyUsage=serverAuth\n")
    openssl("x509", "-req", "-in", "leaf.csr", "-CA", "ca.pem", "-CAkey", "ca.key",
            "-CAcreateserial", "-days", "1", "-extfile", "ext", "-out", "leaf.pem")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.load_cert_chain(folder/"leaf.pem", folder/"leaf.key")
    return ctx, (folder/"ca.pem").read_text()


def receive(listener, ctx, case, trace):
    conn, _ = listener.accept()
    conn.settimeout(5)
    conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

    def reply(s):
        conn.sendall((s+"\r\n").encode())

    def line():
        data = stream.readline(1001)
        if not data:
            raise EOFError
        assert data.endswith(b"\r\n") and len(data) <= 1000
        return data[:-2]

    def expect(prefix):
        data = line()
        trace.append(data.split()[0].decode())
        assert data.startswith(prefix), trace
        return data

    try:
        if case != "implicit":
            stream = conn.makefile("rb")
            reply("220 localhost")
            expect(b"EHLO ")
            if case == "downgrade":
                reply("250-localhost\r\n250 AUTH PLAIN")
                assert stream.read() == b""
                return
            reply("250-localhost\r\n250-AUTH PLAIN\r\n250 STARTTLS")
            expect(b"STARTTLS")
            stream.close()
            reply("220 go")
        conn = ctx.wrap_socket(conn, server_side=True)
        trace.append(conn.version())
        stream = conn.makefile("rb")
        if case == "implicit":
            reply("220 localhost")
        expect(b"EHLO ")
        reply("250-localhost\r\n250 AUTH PLAIN")
        auth = expect(b"AUTH PLAIN ")
        assert base64.b64decode(auth.split()[2]) == b"\x00tester\x00dummy"
        if case == "bad-auth":
            reply("535 denied")
            return
        reply("235 OK")
        expect(b"MAIL FROM:<sender@example.test>")
        reply("250 OK")
        expect(b"RCPT TO:<reader@example.test>")
        if case == "reject":
            reply("550 refused")
            return
        reply("250 OK")
        expect(b"DATA")
        reply("354 go")
        body = bytearray()
        while (row := line()) != b".":
            if row.startswith(b"."):
                assert row.startswith(b"..")
                row = row[1:]
            body.extend(row + b"\r\n")
        if case == "unavailable":
            reply("451 queue unavailable")
            return
        reply("250 queued")
        expect(b"QUIT")
        if case != "lost-quit":
            reply("221 bye")
        return bytes(body)
    except (ssl.SSLError, EOFError, ConnectionResetError):
        if case not in ("wrong-name", "untrusted", "system"):
            raise
    finally:
        conn.close()


def verify(raw, kind, case):
    msg = BytesParser(policy=policy.default.clone(raise_on_defect=True)).parsebytes(raw)
    assert msg["Subject"] == "Hello from Blood"
    assert msg["From"] == "sender@example.test" and msg["To"] == "reader@example.test"
    assert msg["Message-ID"] and msg["Date"]
    types = [p.get_content_type() for p in msg.walk()]
    if case == "large":
        assert types == ["multipart/mixed", "text/plain", "application/octet-stream"]
        part, = msg.iter_attachments()
        assert part.get_filename() == "données.bin"
        assert part.get_payload(decode=True) == fixture.read_bytes()
    elif kind == "mixed":
        assert types == ["multipart/mixed", "multipart/alternative", "text/plain",
                         "text/html", "application/octet-stream", "text/plain"], types
        files = [(p.get_filename(), p.get_payload(decode=True)) for p in msg.iter_attachments()]
        assert files == [("bytes.bin", bytes([0, 1, 127, 128, 255])), ("notes.txt", b"Notes")], files
    else:
        assert types == ["text/"+kind]
    for subtype, content in [("plain", "Hello, café!\n.leading dot\n.\nEnd"),
                             ("html", "<p>Hello, <b>café</b>!</p>")]:
        if kind in (subtype, "mixed"):
            actual = msg.get_body((subtype,)).get_content().replace("\r\n", "\n")
            assert actual in (content, content+"\n"), repr(actual)


def run(client, kind, case="starttls", error=None):
    ctx, ca = wrong if case == "wrong-name" else good
    trace = []
    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.settimeout(5)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("SMTP_", "MAIL_"))}
        env.update(SMTP_PORT=str(listener.getsockname()[1]), SMTP_USER="tester",
                   SMTP_PASSWORD="dummy", MAIL_KIND=kind, SMTP_CA_PEM=wrong[1] if case == "untrusted" else ca,
                   SMTP_MODE="implicit" if case == "implicit" else "starttls")
        if case == "large":
            env.update(MAIL_FILE=str(fixture), MAIL_FILENAME="données.bin")
        if case == "system":
            del env["SMTP_CA_PEM"]
        future = pool.submit(receive, listener, ctx, case, trace)
        start = time.perf_counter_ns()
        result = subprocess.run([CLIENTS[client]], env=env, capture_output=True, timeout=10)
        ms = (time.perf_counter_ns()-start)/1e6
        detail = result.stderr.decode()
        if error:
            assert result.returncode != 0 and error in detail, (trace, detail)
            assert future.result() is None
            if case in ("untrusted", "wrong-name", "system", "downgrade"):
                assert "AUTH" not in trace
        else:
            assert result.returncode == 0, (trace, detail)
            if client == "Blood":
                assert "accepted=1 refused=0 tls=true auth=true" in detail, detail
            raw = future.result()
            verify(raw, kind, case)
            if "--save" in sys.argv and client == "Blood" and case == "starttls" and kind == "mixed":
                (ROOT/"results/mixed.eml").write_bytes(raw)
    return ms, trace


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(1) as pool:
        fixture = Path(tmp)/"payload"
        fixture.write_bytes(bytes(range(256))*1024)
        good = certificates(Path(tmp), "localhost")
        wrong = certificates(Path(tmp), "elsewhere.test")
        for kind, case in [("plain", "starttls"), ("html", "implicit"), ("mixed", "starttls"),
                           ("plain", "large"), ("plain", "lost-quit")]:
            print("PASS", case, kind, *run("Blood", kind, case))
        for case, error in [("downgrade", "TLS unavailable"), ("wrong-name", "TLS failed"),
                            ("untrusted", "TLS failed"), ("system", "TLS failed"),
                            ("bad-auth", "authentication failed"),
                            ("reject", "every recipient refused"), ("unavailable", "451")]:
            print("PASS", case, *run("Blood", "plain", case, error))
        if "--bench" in sys.argv:
            for kind in ["plain", "mixed"]:
                times = {key: [] for key in CLIENTS}
                for i in range(32):
                    for key in (list(times) if i % 2 else reversed(times)):
                        ms, _ = run(key, kind)
                        if i >= 2:
                            times[key].append(round(ms, 3))
                for key, samples in times.items():
                    print(kind, key, "median ms", statistics.median(samples),
                          "p95", sorted(samples)[28], "samples", samples)
