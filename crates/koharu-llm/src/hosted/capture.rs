//! Test only, never for upstream: writes the requests a translator sends a
//! hosted model or a server for a chapter's pages, as each provider family's
//! wire encodes them, so what two pages in a row share can be read off the
//! bytes. The page's numbering, answer and schema are copied from
//! koharu-pipeline's `stages/translate/turn.rs`, which this crate can't reach.

use std::{
    io::{self, Read as _, Write as _},
    net::TcpListener,
    path::PathBuf,
    sync::mpsc,
    time::Duration,
};

use anyhow::{Context as _, Result};
use rig_core::{
    catalog::ModelFacts,
    completion::{GenerationOptions, Message, message::UserContent},
    driver::DynModel,
    http_client::DynHttpClient,
    operation::Completion,
    providers::registry::ProviderId,
    providers::{anthropic, deepseek, gemini, ollama, openai, openai::OpenAIConfig},
};
use serde::{Deserialize, Serialize as _};
use serde_json::{Map, Value, json};

use super::{
    Http, catalog_id, config, lm_studio, model, openai_compatible, spec, unlisted, untimed,
};

/// The translate stage's system prompt for English, with no instructions of
/// the user's.
const SYSTEM: &str = "Translate the manga text in each message into English. Each message is a page's texts as a JSON object, numbered in reading order: translate only the values, and never alter the structure or the keys. Output only the translated JSON, without any explanation.";

#[derive(Deserialize)]
struct Page {
    texts: Vec<String>,
    translations: Vec<String>,
}

fn keys(count: usize) -> Vec<String> {
    let width = count.to_string().len() + 1;
    (1..=count)
        .map(|number| format!("{number:0width$}"))
        .collect()
}

fn numbered(keys: &[String], texts: &[String]) -> String {
    format!("{:#}", object(keys, texts))
}

fn answer(keys: &[String], translations: &[String]) -> String {
    let mut bytes = Vec::new();
    let mut serializer = serde_json::Serializer::with_formatter(&mut bytes, Separators);
    object(keys, translations)
        .serialize(&mut serializer)
        .expect("a JSON value writes to memory");
    String::from_utf8(bytes).expect("serde_json writes UTF-8")
}

struct Separators;

impl serde_json::ser::Formatter for Separators {
    fn begin_array_value<W: ?Sized + io::Write>(
        &mut self,
        out: &mut W,
        first: bool,
    ) -> io::Result<()> {
        self.begin_object_key(out, first)
    }

    fn begin_object_key<W: ?Sized + io::Write>(
        &mut self,
        out: &mut W,
        first: bool,
    ) -> io::Result<()> {
        match first {
            true => Ok(()),
            false => out.write_all(b", "),
        }
    }

    fn begin_object_value<W: ?Sized + io::Write>(&mut self, out: &mut W) -> io::Result<()> {
        out.write_all(b": ")
    }
}

fn object(keys: &[String], texts: &[String]) -> Value {
    Value::Object(
        keys.iter()
            .cloned()
            .zip(texts.iter().cloned().map(Value::String))
            .collect(),
    )
}

fn schema(keys: &[String]) -> Result<schemars::Schema> {
    let properties: Map<String, Value> = keys
        .iter()
        .map(|key| (key.clone(), json!({"type": "string"})))
        .collect();
    schemars::Schema::try_from(json!({
        "type": "object",
        "properties": properties,
        "required": keys,
        "additionalProperties": false,
    }))
    .context("the answer's schema isn't valid")
}

/// A server that keeps each request it gets and refuses it, so nothing is
/// sent again.
fn server() -> Result<(String, mpsc::Receiver<(String, Vec<u8>)>)> {
    let listener = TcpListener::bind("127.0.0.1:0")?;
    let base = format!("http://{}", listener.local_addr()?);
    let (sender, receiver) = mpsc::channel();
    std::thread::spawn(move || {
        for stream in listener.incoming() {
            let Ok(mut stream) = stream else { continue };
            let mut buffer = Vec::new();
            let mut chunk = [0u8; 65536];
            let mut head = None;
            while head.is_none() {
                let read = stream.read(&mut chunk).unwrap_or(0);
                if read == 0 {
                    break;
                }
                buffer.extend_from_slice(&chunk[..read]);
                head = buffer.windows(4).position(|it| it == b"\r\n\r\n");
            }
            let Some(end) = head else { continue };
            let head = String::from_utf8_lossy(&buffer[..end]).into_owned();
            let length = head
                .lines()
                .filter_map(|line| line.split_once(':'))
                .find(|(name, _)| name.eq_ignore_ascii_case("content-length"))
                .and_then(|(_, value)| value.trim().parse::<usize>().ok())
                .unwrap_or(0);
            while buffer.len() < end + 4 + length {
                let read = stream.read(&mut chunk).unwrap_or(0);
                if read == 0 {
                    break;
                }
                buffer.extend_from_slice(&chunk[..read]);
            }
            let reply = r#"{"error":{"message":"captured","type":"invalid_request_error"}}"#;
            let _ = write!(
                stream,
                "HTTP/1.1 400 Bad Request\r\ncontent-type: application/json\r\ncontent-length: {}\r\nconnection: close\r\n\r\n{reply}",
                reply.len(),
            );
            let _ = sender.send((head, buffer[end + 4..].to_vec()));
        }
    });
    Ok((base, receiver))
}

/// A model of a vendor rig's catalog files, reached at `base`.
fn listed(vendor: &str, id: &str, base: &str) -> Result<DynModel<Completion>> {
    let filed = catalog_id(vendor)?;
    Ok(model(
        config(filed, "key".to_owned(), Some(base.to_owned()))?,
        spec(filed, id),
        DynHttpClient::new(Http::default()),
    ))
}

/// A model on a server that speaks OpenAI's Chat Completions, as
/// `openai_compatible::connect` and `lm_studio::connect` build one, without
/// the stored key or the server's model list.
fn served(vendor: &str, base: &str, window: Option<u32>) -> Result<DynModel<Completion>> {
    let mut model = OpenAIConfig::new("key".to_owned())
        .with_base_url(format!("{base}/v1"))
        .connect(Http::default())
        .chat("served-model");
    let spec = unlisted(ProviderId::declare(vendor)?, "served-model");
    let spec = match window {
        Some(tokens) => spec.with_context_window(tokens),
        None => spec,
    };
    model.wire = model.wire.with_facts(ModelFacts::new(spec));
    Ok(untimed(model))
}

#[tokio::test]
#[ignore = "writes files; set KOHARU_CAPTURE_PAGES and KOHARU_CAPTURE_DIR"]
async fn capture_page_requests() -> Result<()> {
    let pages: Vec<Page> = serde_json::from_slice(&std::fs::read(
        std::env::var("KOHARU_CAPTURE_PAGES").context("KOHARU_CAPTURE_PAGES isn't set")?,
    )?)?;
    let dir = PathBuf::from(std::env::var("KOHARU_CAPTURE_DIR")?);
    let (base, requests) = server()?;
    let models = [
        (
            "openai-compatible",
            served(openai_compatible::PROVIDER_NAME, &base, Some(32_768))?,
        ),
        ("lmstudio", served(lm_studio::PROVIDER_NAME, &base, None)?),
        (
            "anthropic",
            listed(anthropic::PROVIDER_NAME, "claude-sonnet-5-5", &base)?,
        ),
        ("openai", listed(openai::PROVIDER_NAME, "gpt-6-sol", &base)?),
        (
            "gemini",
            listed(gemini::PROVIDER_NAME, "gemini-2.5-flash", &base)?,
        ),
        (
            "deepseek",
            listed(deepseek::PROVIDER_NAME, "deepseek-v4-flash", &base)?,
        ),
        (
            "ollama",
            listed(ollama::PROVIDER_NAME, "qwen3.5:9b", &base)?,
        ),
    ];
    let wanted = std::env::var("KOHARU_CAPTURE_VENDORS").unwrap_or_default();
    for (name, model) in models {
        if !wanted.is_empty() && !wanted.split(',').any(|it| it == name) {
            continue;
        }
        let spec = model.spec().context("the model has no spec")?;
        println!(
            "{name}: vendor {} id {} structured_output {} window {:?}",
            spec.provider.vendor(),
            spec.id,
            spec.structured_output,
            spec.context_window,
        );
        let folder = dir.join(name);
        std::fs::create_dir_all(&folder)?;
        for (index, page) in pages.iter().enumerate() {
            let page_keys = keys(page.texts.len());
            let history = pages[..index].iter().flat_map(|before| {
                let keys = keys(before.texts.len());
                [
                    Message::user(numbered(&keys, &before.texts)),
                    Message::assistant(answer(&keys, &before.translations)),
                ]
            });
            // KOHARU_CAPTURE_LOOSE=1 asks with a schema that names no keys,
            // to see what a request's front looks like when no page's own
            // text sits in it.
            let schema = match std::env::var("KOHARU_CAPTURE_LOOSE").as_deref() {
                Ok("1") => schemars::Schema::try_from(json!({
                    "type": "object",
                    "additionalProperties": {"type": "string"},
                }))?,
                _ => schema(&page_keys)?,
            };
            let agent = crate::answers(&model, schema)
                .preamble(SYSTEM)
                .options(GenerationOptions::default())
                .build();
            let message = Message::from(vec![UserContent::text(numbered(&page_keys, &page.texts))]);
            // The server refuses every request, so the answer is an error.
            let _ = agent.prompt(message).history(history).await;
            let (head, body) = requests
                .recv_timeout(Duration::from_secs(10))
                .with_context(|| format!("{name} sent nothing for page {}", index + 1))?;
            std::fs::write(folder.join(format!("{:03}.json", index + 1)), body)?;
            std::fs::write(folder.join(format!("{:03}.head", index + 1)), head)?;
        }
    }
    Ok(())
}
