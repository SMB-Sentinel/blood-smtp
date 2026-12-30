# The email that broke before it left the laptop

## 1. Zero tests ran

I picked Miskoto's mail library because it already knew how to put a message together and talk to a mail server. I expected the first bug to show up somewhere in that conversation. Blood stopped me before the first test. The giveaway on screen was `executed=0` next to `refused=1`.

The lockfile, a receipt for the exact code a project depends on, still pointed to Blood 0.0.25 for the two packages handling encrypted connections. The 0.0.27 compiler wanted its own release. Running `blood pkg update` got me through the first door.

## 2. Who actually does the encryption?

The next check flagged four functions. Even closing the connection needed something called `tls.Tls`. In this release, a function has to declare that it needs access to a TLS implementation. That requirement travels up the chain until the application chooses one.

I followed the calls from the socket back to the program's starting point. I chose OpenSSL for Linux. Blood makes you explicitly allow the package to call native C code. You can see the decision in example/package.blood and the two OpenSSL names in main.blood.

There was a second change hiding underneath. Starting a secure connection can now fail immediately. I had to handle that error and make sure the temporary random seed was still wiped on the failure path.

## 3. Green tests, missing executable

All 28 tests passed in Blood's virtual machine. Then the native build stopped with `could not start clang`. This machine was missing a tool the native build needed. I unpacked Debian's Clang 19 packages in a temporary directory and the build finished.

A smaller surprise came from the example. I guessed there would be a println function on the console service. Blood suggested write_out instead. I used eprintln for status and added the actual SMTP error because an unhandled failure initially printed only `blood failure: smtp.Error`.

## 4. Make the server prove it

The original example probed public servers. I replaced it with a sender and built a tiny local post office in Python. The workspace initially blocked even a local socket, so I ran the harness with loopback access. The server got a temporary certificate. I gave the sender its issuing certificate without changing the computer's trusted roots.

The best shot for the video is the first trace in results/run.txt. The sender says hello twice. The first hello asks whether encryption is available. After the secure channel opens, the sender asks again. Only then does it send the login. Switch to the wrong-name trace and it stops before the password ever leaves the client.

Open results/mixed.eml in a mail reader, then open it as text. The same email has a plain version, an HTML version and two files. The server decoded those files and compared the bytes. I also sent a quarter-megabyte file with an accented name to make the client write more than one chunk.

## 5. The missing goodbye

What happens if the server says it has the mail, then hangs up without saying goodbye? The old driver could turn that into a failed send. An automatic retry could deliver a second copy. I changed the driver to keep the acceptance and made the test server deliberately skip the goodbye. The client counted one accepted message. The separate test where the server actually refused to queue the mail still failed as intended.

## 6. What the stopwatch can tell us

Blood only accepts the fuzzing option in its virtual machine, so I ran the randomized tests there and built both senders in release mode for timing. The Rust and Blood programs sent the same content to the same server. Every run started a new process. Blood finished sooner here, but the absolute times moved around between runs. A busy web service might keep its connections open for hours. This experiment tells us about a command that starts, sends one email and exits.

For the closing shot, show the captured mail alongside the test output. The strongest claim is simple. A program compiled with Blood 0.0.27 delivered real mail over verified TLS to a server we controlled, and we checked what came out the other end.
