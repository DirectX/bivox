//! GigaAM streaming model: sessions + tokenizer pieces.
use ort::session::Session;
use serde::Deserialize;
use std::collections::HashMap;

pub struct Model {
    pub fe: Session,
    pub enc: Session,
    pub heads: HashMap<String, (Session, Session)>, // head -> (decoder, joint)
    pub pieces: HashMap<String, Vec<String>>,        // head -> vocab pieces
    pub ctx: u32,
    pub blank: i64,
}

#[derive(Deserialize)]
struct TokJson {
    pieces: Vec<String>,
}

impl Model {
    pub fn load(md: &str, ctx: u32) -> Result<Model, Box<dyn std::error::Error>> {
        let sd = format!("{md}/onnx/streaming");
        let fe = Session::builder()?
            .with_intra_threads(4)?
            .commit_from_file(format!("{sd}/v4_rnnt_dynamic_stream_frontend.onnx"))?;
        let enc = Session::builder()?
            .with_intra_threads(8)?
            .commit_from_file(format!("{sd}/v4_rnnt_dynamic_stream_step.onnx"))?;
        let mut heads = HashMap::new();
        let mut pieces = HashMap::new();
        for h in ["e2e", "raw"] {
            let dec = Session::builder()?
                .with_intra_threads(2)?
                .commit_from_file(format!("{sd}/v4_rnnt_dynamic_{h}_decoder.onnx"))?;
            let jnt = Session::builder()?
                .with_intra_threads(2)?
                .commit_from_file(format!("{sd}/v4_rnnt_dynamic_{h}_joint.onnx"))?;
            heads.insert(h.to_string(), (dec, jnt));
            let t: TokJson = serde_json::from_str(&std::fs::read_to_string(format!(
                "{md}/onnx/golden/tokenizer_{h}.json"))?)?;
            pieces.insert(h.to_string(), t.pieces);
        }
        Ok(Model { fe, enc, heads, pieces, ctx, blank: 1024 })
    }

    pub fn new_stream(&self, head: &str) -> Stream {
        Stream::new(head.to_string(), self)
    }
}

use crate::stream::Stream;
