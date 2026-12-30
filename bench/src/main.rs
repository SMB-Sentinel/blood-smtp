use lettre::{
    message::{header::ContentType, Attachment, MultiPart, SinglePart},
    transport::smtp::{
        authentication::Credentials,
        client::{Certificate, CertificateStore, Tls, TlsParameters},
    },
    Message, SmtpTransport, Transport,
};
use std::env::var;

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let builder = Message::builder()
        .from("sender@example.test".parse()?)
        .to("reader@example.test".parse()?)
        .message_id(None)
        .subject("Hello from Blood");
    let text = "Hello, café!\n.leading dot\n.\nEnd".to_string();
    let msg = match var("MAIL_KIND")?.as_str() {
        "plain" => builder.singlepart(SinglePart::plain(text))?,
        "mixed" => builder.multipart(
            MultiPart::mixed()
                .multipart(MultiPart::alternative_plain_html(
                    text,
                    "<p>Hello, <b>café</b>!</p>".to_string(),
                ))
                .singlepart(Attachment::new("bytes.bin".into()).body(
                    vec![0u8, 1, 127, 128, 255],
                    "application/octet-stream".parse()?,
                ))
                .singlepart(Attachment::new("notes.txt".into()).body(
                    "Notes".to_string(), ContentType::TEXT_PLAIN,
                )),
        )?,
        _ => unreachable!(),
    };
    let roots = Certificate::from_pem(var("SMTP_CA_PEM")?.as_bytes())?;
    let tls = TlsParameters::builder("localhost".into())
        .certificate_store(CertificateStore::None)
        .add_root_certificate(roots)
        .build()?;
    let transport = SmtpTransport::builder_dangerous("localhost")
        .port(var("SMTP_PORT")?.parse()?)
        .tls(Tls::Required(tls))
        .credentials(Credentials::new(var("SMTP_USER")?, var("SMTP_PASSWORD")?))
        .build();
    eprintln!("{}", transport.send(&msg)?.code());
    Ok(())
}
