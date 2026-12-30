//! Measurement only: a translation-shaped conversation through a real model,
//! once a token a pass and once with forced tokens batched, to compare the
//! replies token for token and count the passes each took.
//!
//! `KOHARU_TEST_LLAMA=<folder of llama.cpp's libraries> KOHARU_TEST_GGUF=<model>
//! cargo test -p koharu-llm --release forced -- --ignored --nocapture`

use std::{
    path::PathBuf,
    sync::{atomic::Ordering, mpsc},
    time::Instant,
};

use koharu_runtime::{Backend, Device};
use serde_json::{Value, json};

use super::{FORCED, Files, Job, OUTPUTS, REPLIES, SNAPSHOTS, Stats, Step, serve};
use crate::local::{Sampling, Size, template::Rendering};

const SYSTEM: &str = "Translate the manga text in each message into English. Each message is a page's texts as a JSON object, numbered in reading order: translate only the values, and never alter the structure or the keys. Output only the translated JSON, without any explanation.";

/// Pages of made-up dialogue, a text a string.
const PAGES: &[&[&str]] = &[
    &[
        "おはよう、ユキ!",
        "…おはよう。今日は早いね",
        "だって今日は文化祭の準備でしょ?",
        "あっ",
        "忘れてた…!",
    ],
    &[
        "ガラッ",
        "遅いぞ、二人とも",
        "すみません、先輩!ユキが寝坊して…",
        "してない!",
        "まあいい。看板の色塗りを頼む。ペンキは倉庫にあるはずだ",
        "はーい",
    ],
    &[
        "倉庫って、あの古い建物?",
        "そう。幽霊が出るって噂の",
        "やめてよ…そういうの苦手なんだから",
        "ギィィ…",
        "ひっ",
        "ただの風だよ。ほら、行くよ",
    ],
    &[
        "暗いな…電気はどこだ",
        "カチッ",
        "あれ?つかない",
        "懐中電灯ならあるよ。防災バッグに入れておいたの",
        "さすがユキ、準備がいいね",
        "…今、何か動かなかった?",
        "え?",
    ],
    &[
        "ドン!",
        "きゃああああ!",
        "落ち着け!猫だ!ただの猫だって!",
        "にゃー",
        "…猫?",
        "首輪をしてる。誰かの飼い猫かな",
    ],
    &[
        "この子、文化祭の間うちのクラスで預かれないかな",
        "先生に聞いてみないとわからないけど、きっと人気者になるよ",
        "名前は?",
        "ペンキ",
        "安直すぎる",
        "にゃ",
        "ほら、気に入ったって",
    ],
    &[
        "それで、肝心のペンキは見つかったのか?",
        "あ",
        "……",
        "お前たち、何をしに行ったんだ",
        "猫を拾いに…?",
        "はぁ…もう一度行ってこい。今度は猫を置いてな",
    ],
    &[
        "三日後",
        "すごい人だね…!",
        "看板、間に合ってよかった。あの時はどうなることかと思ったけど",
        "ペンキのおかげだよ",
        "どっちの?",
        "両方!",
        "にゃー",
        "いらっしゃいませ!二年三組の喫茶店へようこそ!",
    ],
];

struct Loaded {
    jobs: mpsc::Sender<Job>,
    template: crate::local::template::Template,
}

fn start(model: PathBuf) -> Loaded {
    let device: &'static Device = Box::leak(Box::new(Device {
        name: "CPU".to_owned(),
        index: 0,
        description: "CPU".to_owned(),
        backend: Backend::Cpu,
        integrated: true,
    }));
    let files = Files {
        model,
        projector: None,
        device,
        template: None,
    };
    let size = Size {
        sequences: 1,
        context: std::env::var("KOHARU_TEST_CONTEXT")
            .ok()
            .and_then(|context| context.parse().ok())
            .unwrap_or(8192),
        images: false,
    };
    let (jobs, queue) = mpsc::channel();
    let (ready, loaded) = mpsc::sync_channel(1);
    std::thread::spawn(move || serve(files, size, ready, queue));
    let loaded = loaded
        .recv()
        .expect("the model's thread stopped")
        .expect("the model loads");
    Loaded {
        jobs,
        template: loaded.template,
    }
}

fn keys(count: usize) -> Vec<String> {
    let width = count.to_string().len() + 1;
    (1..=count)
        .map(|number| format!("{number:0width$}"))
        .collect()
}

fn schema(keys: &[String]) -> String {
    let properties: serde_json::Map<String, Value> = keys
        .iter()
        .map(|key| (key.clone(), json!({"type": "string"})))
        .collect();
    json!({
        "type": "object",
        "properties": properties,
        "required": keys,
        "additionalProperties": false,
        "x-guidance": {
            "item_separator": ", ",
            "key_separator": ": ",
            "whitespace_flexible": false,
        },
    })
    .to_string()
}

/// The conversation, a page a turn with the pages before it as history; each
/// reply's text and cost.
fn converse(model: PathBuf, mode: &str) -> (Vec<String>, Vec<Stats>, f64) {
    FORCED.store(mode == "1", Ordering::Relaxed);
    SNAPSHOTS.store(mode == "2", Ordering::Relaxed);
    OUTPUTS.store(mode == "3", Ordering::Relaxed);
    REPLIES.lock().unwrap().clear();
    let loaded = start(model);
    let mut messages = vec![json!({"role": "system", "content": SYSTEM})];
    let mut replies = Vec::new();
    let began = Instant::now();
    let pages = std::env::var("KOHARU_TEST_PAGES")
        .ok()
        .and_then(|pages| pages.parse().ok())
        .unwrap_or(PAGES.len());
    for texts in PAGES.iter().cycle().take(pages) {
        let keys = keys(texts.len());
        let page: serde_json::Map<String, Value> = keys
            .iter()
            .cloned()
            .zip(texts.iter().map(|text| json!(text)))
            .collect();
        messages.push(json!({"role": "user", "content": format!("{:#}", Value::Object(page))}));
        let prompt = loaded
            .template
            .render(&Rendering {
                messages: &messages,
                thinking: false,
                target: Some("English"),
                ..Rendering::default()
            })
            .expect("the template renders");
        let (frames, mut steps) = tokio::sync::mpsc::unbounded_channel();
        loaded
            .jobs
            .send(Job {
                prompt,
                images: Vec::new(),
                sampling: Sampling {
                    temperature: Some(0.0),
                    max_tokens: Some(1024),
                    ..Sampling::default()
                },
                schema: Some(schema(&keys)),
                answer_after: None,
                frames,
            })
            .expect("the model's thread runs");
        let mut reply = String::new();
        loop {
            match steps
                .blocking_recv()
                .expect("the reply ends")
                .expect("the reply decodes")
            {
                Step::Text(text) => reply.push_str(&text),
                Step::End { .. } => break,
            }
        }
        messages.push(json!({"role": "assistant", "content": reply}));
        replies.push(reply);
    }
    let took = began.elapsed().as_secs_f64();
    let stats = std::mem::take(&mut *REPLIES.lock().unwrap());
    (replies, stats, took)
}

#[test]
#[ignore = "needs KOHARU_TEST_LLAMA and KOHARU_TEST_GGUF"]
fn forced_tokens_decode_to_the_same_reply() {
    if std::env::var_os("KOHARU_TEST_LOG").is_some() {
        tracing_subscriber::fmt()
            .with_max_level(tracing::Level::INFO)
            .init();
    }
    let folder = PathBuf::from(std::env::var("KOHARU_TEST_LLAMA").expect("KOHARU_TEST_LLAMA"));
    let model = PathBuf::from(std::env::var("KOHARU_TEST_GGUF").expect("KOHARU_TEST_GGUF"));
    let library = |name: &str| {
        let (prefix, suffix) = (std::env::consts::DLL_PREFIX, std::env::consts::DLL_SUFFIX);
        folder.join(format!("{prefix}{name}{suffix}"))
    };
    let (llama, mtmd, common) = (library("llama"), library("mtmd"), library("llama-common"));
    koharu_llama_sys::load(&[&llama, &mtmd, &common]).expect("llama.cpp loads");

    // Which two ways to compare: 0 a token a pass, 1 forced tokens batched,
    // 2 a token a pass with a recurrent state's snapshots kept, 3 a token a
    // pass with graphs reserved for one output a sequence.
    let modes = std::env::var("KOHARU_TEST_MODES").unwrap_or_else(|_| "0,1".to_owned());
    let (first, second) = modes.split_once(',').expect("two modes");
    let (plain, plain_stats, plain_took) = converse(model.clone(), first);
    let (batched, batched_stats, batched_took) = converse(model, second);
    let mut same = true;
    for (page, (plain, batched)) in plain_stats.iter().zip(&batched_stats).enumerate() {
        let differs = plain
            .tokens
            .iter()
            .zip(&batched.tokens)
            .position(|(plain, batched)| plain != batched)
            .or((plain.tokens.len() != batched.tokens.len())
                .then(|| plain.tokens.len().min(batched.tokens.len())));
        same &= differs.is_none();
        println!(
            "page {:2}: tokens {:3} | passes {:3} -> {:3} | batches {:2}, drafted {:3}, accepted {:3} | prompt {} reused {} -> {} in {:.0} -> {:.0} ms | reply {:.0} ms -> {:.0} ms{}",
            page + 1,
            plain.output_tokens,
            plain.passes,
            batched.passes,
            batched.batches,
            batched.drafted,
            batched.accepted,
            batched.prompt_tokens,
            plain.reused,
            batched.reused,
            plain.prompt.as_secs_f64() * 1000.0,
            batched.prompt.as_secs_f64() * 1000.0,
            plain.reply.as_secs_f64() * 1000.0,
            batched.reply.as_secs_f64() * 1000.0,
            differs.map_or(String::new(), |at| format!("  TOKENS DIFFER from {at}")),
        );
    }
    let sum = |stats: &[Stats], of: fn(&Stats) -> u32| stats.iter().map(of).sum::<u32>();
    let time = |stats: &[Stats], of: fn(&Stats) -> std::time::Duration| {
        stats
            .iter()
            .map(of)
            .sum::<std::time::Duration>()
            .as_secs_f64()
    };
    println!(
        "prompts {:.1} s -> {:.1} s, replies {:.1} s -> {:.1} s",
        time(&plain_stats, |it| it.prompt),
        time(&batched_stats, |it| it.prompt),
        time(&plain_stats, |it| it.reply),
        time(&batched_stats, |it| it.reply),
    );
    println!(
        "modes {modes}: passes {} -> {}, drafted {}, accepted {}, conversation {plain_took:.1} s -> {batched_took:.1} s, replies {}",
        sum(&plain_stats, |it| it.passes),
        sum(&batched_stats, |it| it.passes),
        sum(&batched_stats, |it| it.drafted),
        sum(&batched_stats, |it| it.accepted),
        if same { "the same" } else { "DIFFER" },
    );
    for (plain, batched) in plain.iter().zip(&batched) {
        println!("  {plain}");
        if plain != batched {
            println!("! {batched}");
        }
    }
}

/// Measurement only: how long llama.cpp takes to split a long conversation
/// into tokens, as each page's request does with its whole history.
#[test]
#[ignore = "needs KOHARU_TEST_LLAMA and KOHARU_TEST_GGUF"]
fn tokenizing_a_long_conversation() {
    use koharu_llama::{
        llama_backend::LlamaBackend,
        model::{LlamaModel, params::LlamaModelParams},
    };

    let folder = PathBuf::from(std::env::var("KOHARU_TEST_LLAMA").expect("KOHARU_TEST_LLAMA"));
    let model = PathBuf::from(std::env::var("KOHARU_TEST_GGUF").expect("KOHARU_TEST_GGUF"));
    let library = |name: &str| {
        let (prefix, suffix) = (std::env::consts::DLL_PREFIX, std::env::consts::DLL_SUFFIX);
        folder.join(format!("{prefix}{name}{suffix}"))
    };
    let (llama, mtmd, common) = (library("llama"), library("mtmd"), library("llama-common"));
    koharu_llama_sys::load(&[&llama, &mtmd, &common]).expect("llama.cpp loads");
    let backend = LlamaBackend::init().expect("llama.cpp starts");
    let params = LlamaModelParams::default().with_vocab_only(true);
    let model =
        LlamaModel::load_from_file(&backend, &model, &params).expect("the vocabulary loads");

    for exchanges in [1usize, 10, 25, 50, 100, 150] {
        let mut prompt = format!("<|im_start|>system\n{SYSTEM}<|im_end|>\n");
        for turn in 0..exchanges {
            let texts = PAGES[turn % PAGES.len()];
            let keys = keys(texts.len());
            let page: serde_json::Map<String, Value> = keys
                .iter()
                .cloned()
                .zip(texts.iter().map(|text| json!(text)))
                .collect();
            let answer: serde_json::Map<String, Value> = keys
                .iter()
                .cloned()
                .zip(texts.iter().map(|text| {
                    json!(format!(
                        "That is what she said about it, in {} letters!",
                        text.len()
                    ))
                }))
                .collect();
            prompt.push_str(&format!(
                "<|im_start|>user\n{:#}<|im_end|>\n<|im_start|>assistant\n{}<|im_end|>\n",
                Value::Object(page),
                Value::Object(answer),
            ));
        }
        prompt.push_str("<|im_start|>assistant\n<think>\n\n</think>\n\n");
        let mut best = f64::MAX;
        let mut tokens = 0;
        for _ in 0..3 {
            let began = Instant::now();
            tokens = model.vocab().tokenize(prompt.as_bytes(), true, true).len();
            best = best.min(began.elapsed().as_secs_f64() * 1000.0);
        }
        println!(
            "{exchanges:3} exchanges: {:6} bytes, {tokens:5} tokens, tokenized in {best:.2} ms",
            prompt.len()
        );
    }
}
