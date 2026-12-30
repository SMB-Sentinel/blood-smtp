# blood-smtp

В этой ветке пример использует OpenSSL в Linux. Ниже описан исходный пример на Blood. Для запуска обновлённой версии см. [README.md](README.md).

[English](README.md) · **Русский**

Отправка почты из [Blood](https://github.com/anomalyco/blood). В проекте сборщик MIME-писем, SMTP-клиент и драйвер, который подключает клиент к серверу по TCP и TLS. Всё написано на чистом Blood, без FFI и без `unsafe`.

| Пакет | Папка | Что делает | Доступ к системе |
|---|---|---|---|
| `smtp` | [`smtp/`](smtp) | Собирает письма и ведёт SMTP-диалог. С сокетами сам не работает (подход sans-I/O). | никакого (`caps: []`) |
| `smtp.net` | [`smtp/net/`](smtp/net) | Подключается к серверу (DNS, TCP по IPv4), включает TLS 1.3 и ведёт `smtp.Client` | `Clock`, `Fs`, `Net`, `Random` |

> **Статус: 0.1, ранняя альфа.** TLS берётся из `pkg/tls` самого Blood, а его авторы предупреждают, что он не прошёл аудит и для продакшена не годится. Это касается и почты, отправленной через него.

## Установка

Добавьте оба пакета в `package.blood`. `smtp.net` использует пакеты Blood `tls` и `tls.io`. Им нужно явно выдать права, так же как при подключении `http` из Blood:

> В Blood 0.0.27 нужно явно выбрать реализацию TLS. В примере используется непроверенная реализация на Blood. Вместо COMMIT_SHA укажите полный хеш коммита (git rev-parse HEAD). В теге v0.1.0 этого исправления нет.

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

Потом выполните `blood pkg lock`. Lock-файл закрепит конкретный коммит.

## Отправить письмо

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
            id: "order-42",                  // [A-Za-z0-9._-], у каждого письма свой
        }
        let cfg = smtp.Config {
            helo_name: "app.example.com",
            auth: .Some(smtp.Credentials { user: "shop@example.com", password: std.sys.Env.var("SMTP_PASSWORD") ?? "" }),
        }
        let server = smtp.net.Server { host: "smtp.example.com" }   // порт 587, STARTTLS, 30 с
        try {
            let report = smtp.net.send(server, cfg, smtp.Envelope.from_message(m)?)?
            std.sys.Stdio.eprintln("queued as ${report.queued}, refused ${report.refused.len()}")
            0
        } catch {
            e => {
                std.sys.Stdio.eprintln("not sent: $e")   // например "rejected by server at RCPT TO: 550 5.1.1 ..."
                1
            }
        }
    }
}
```

- **Порт 587 с `tls: .StartTls`** (это значение по умолчанию) предназначен для отправки почты. **Порт 465 с `.Implicit`** включает TLS с первого байта. `.Plaintext` подходит только для локального ретранслятора, и логин с паролем в этом режиме не принимаются.
- `Server.timeout_ms` задаёт один срок на всю доставку: DNS, подключение, TLS и все ответы сервера.
- Сертификат должен быть выписан на `host`. Клиент проверяет его по системным корневым сертификатам и не примет вместо имени IP-адрес сервера или другое имя.
- Если сервер отказал одному получателю, остальные письмо всё равно получат. Отказы лежат в `report.refused`. Если отказали всем, отправка завершается ошибкой `NoRecipients`.

## Что умеет сборщик писем

- Простой текст, HTML или оба варианта (`multipart/alternative`), вложения (`multipart/mixed`).
- На выходе только 7-битные данные и переводы строк CRLF. Текст кодируется в quoted-printable UTF-8, вложения в base64. Кириллица в теме и именах кодируется по RFC 2047, в именах файлов по RFC 2231.
- Получатели из `bcc` письмо получают, но в заголовках их не видно.
- Через `headers` можно добавить свои заголовки (`List-Unsubscribe`, `X-…`). Заголовки, которые сборщик пишет сам (`From`, `Bcc`, `Subject` и другие), так подменить нельзя.

## Безопасность

Цель: почтовый код, написанный на скорую руку, в том числе ИИ-ассистентом, должен быть безопасным по умолчанию.

- **Пароль не уходит без TLS.** Настройку `Credentials` вместе с `.Plaintext` клиент отклоняет ещё при создании. В режиме `.StartTls` отправка обрывается до передачи любых секретов, если сервер не предлагает STARTTLS или отказывает в нём. Фаззинг-тест гоняет клиент через тысячи враждебных диалогов с сервером и проверяет, что `AUTH` ни разу не уходит раньше TLS-рукопожатия. Когда проверку TLS в клиенте нарочно отключили, тест поймал это примерно на 4600-м случае.
- **Инъекция при STARTTLS (CVE-2011-0411).** Байты, пришедшие между ответом сервера `220` и рукопожатием, мог подставить атакующий. Клиент не читает их, а рвёт соединение. После перехода на TLS он забывает всё, что сервер сообщил до шифрования, и заново отправляет EHLO (RFC 3207).
- **SMTP smuggling (CVE-2023-51766).** Любые CR, LF и CRLF в теле письма превращаются в CRLF, а точки в начале строк удваиваются. Поэтому ни на каком сервере содержимое письма не может досрочно завершить DATA и протащить за собой посторонние команды.
- **Инъекция заголовков и команд.** Адрес должен иметь простой вид `local@domain`, без пробелов, управляющих символов и `<>()[],;:"\`. Переводы строк в теме, именах и дополнительных заголовках отклоняются. Имя для EHLO и типы вложений тоже проверяются.
- **Враждебный сервер.** Ответы ограничены по размеру: 2 КиБ на строку и 128 строк. У всех строк многострочного ответа должен быть один и тот же код, строки должны заканчиваться на CRLF. Разбор ответов прогнан фаззингом и никогда не падает. В сервере на Blood такое падение (trap) убило бы весь процесс.
- **Секреты.** Буфер AUTH PLAIN и затравка TLS затираются после использования, а сообщения об ошибках никогда не содержат учётных данных.

## Другие транспорты и тесты

`smtp.Client` только говорит, что делать дальше. Поэтому одно и то же ядро работает поверх любого соединения, а в тестах вообще без соединения:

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

Строительные блоки тоже открыты: `parse_reply`, `dot_stuff`, `push_quoted_printable`, `push_base64_lines`, `push_header_text`, `format_date` и `check_address`.

## Ошибки

`smtp.Error { kind, stage, code, detail }` печатается в виде `вид at этап: код подробности`, и ответ сервера сохраняется дословно:

- `rejected by server at RCPT TO: 550 5.1.1 No such user`
- `TLS unavailable at EHLO: server does not offer STARTTLS`
- `TLS failed at connect: Error.Cert { fault: CertError.NameMismatch, depth: 0 }`

## Пока не поддерживается

PIPELINING, SMTPUTF8 (адреса не на латинице), DSN, AUTH XOAUTH2, IPv6, отправка многих писем через одно соединение и клиентский сертификат.

## Разработка

```sh
blood test --engine vm                                        # 29 тестов
blood test --engine vm -k 'whatever a server' --fuzz 30s      # фаззинг: пароль не уходит до TLS
blood run smtp.example.main                                   # живые проверки, см. ниже
```

[`example/`](example) запускает живые проверки на Gmail. Письма при этом не отправляются: без логина каждая проверка останавливается на MAIL FROM.

| Проверка | Ожидаемый результат |
|---|---|
| 587, STARTTLS | TLS 1.3 и повторный EHLO, затем `530 Authentication Required` |
| 465, TLS сразу | то же самое |
| 587, без шифрования | `530 Must issue a STARTTLS command first` |
| Gmail по голому IP | `TLS failed: CertError.NameMismatch` |
| несуществующий хост | `DnsError.NotFound` |

## Лицензия

[MIT](LICENSE), как и у самого Blood.
