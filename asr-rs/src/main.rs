use ort::session::Session;
use ort::value::{Tensor, Value};
use std::time::Instant;

fn sess(dir: &str, f: &str, threads: usize) -> ort::Result<Session> {
    Session::builder()?.with_intra_threads(threads)?
        .commit_from_file(format!("{dir}/{f}"))
}

fn zf(shape: &[usize]) -> Value {
    let n = shape.iter().product();
    Tensor::from_array((shape.to_vec(), vec![0f32; n].into_boxed_slice())).unwrap().into()
}
fn zi(shape: &[usize], v: i64) -> Value {
    let n = shape.iter().product();
    Tensor::from_array((shape.to_vec(), vec![v; n].into_boxed_slice())).unwrap().into()
}

fn main() -> ort::Result<()> {
    let dir = "/home/denis/projects/ai/bivox/models/onnx/streaming";
    let t0 = Instant::now();
    let mut fe = sess(dir, "v4_rnnt_dynamic_stream_frontend.onnx", 4)?;
    let mut enc = sess(dir, "v4_rnnt_dynamic_stream_step.onnx", 8)?;
    let mut dec = sess(dir, "v4_rnnt_dynamic_e2e_decoder.onnx", 2)?;
    let mut jnt = sess(dir, "v4_rnnt_dynamic_e2e_joint.onnx", 2)?;
    println!("load all streaming: {:.1}s", t0.elapsed().as_secs_f64());

    let mel = Tensor::from_array((vec![1usize, 64, 32], vec![0.1f32; 64 * 32].into_boxed_slice()))?;
    let out = fe.run(ort::inputs![
        mel, zi(&[1], 32),
        zf(&[1, 1, 2, 64]), zf(&[1, 16, 1, 64]), zf(&[1, 32, 1, 31]), zf(&[1, 64, 2, 15])
    ])?;
    let (pe_shape, pe_data) = out[0].try_extract_tensor::<f32>()?;
    let feats: Vec<f32> = pe_data.to_vec();
    let n_frames = feats.len() / 768;
    println!("pre_encoded {} frames (shape {:?})", n_frames, pe_shape.to_vec());

    let (vl_shape, vl_data) = out[1].try_extract_tensor::<i64>()?;
    let vl = Tensor::from_array((vl_shape.to_vec(), vl_data.to_vec().into_boxed_slice()))?;
    let mut enc_in: Vec<Value> = vec![
        Tensor::from_array((vec![1usize, n_frames, 768], feats.into_boxed_slice()))?.into(),
        vl.into(),
        zi(&[1], 8), zi(&[1], 0), zi(&[1], 0),
    ];
    for i in 0..54 {
        let shape = match i {
            3 | 7 | 11 | 15 | 41 | 45 | 49 | 53 => vec![1usize, 768, 2],
            16..=37 => vec![1usize, 16, 1024],
            _ => vec![1usize, 32, 768],
        };
        enc_in.push(zf(&shape));
    }
    let names: Vec<String> = enc.inputs.iter().map(|i| i.name.to_string()).collect();
    let pairs: Vec<(String, Value)> = names.into_iter().zip(enc_in).collect();
    let t = Instant::now();
    let r = enc.run(pairs);
    match r {
        Ok(outs) => {
            println!("encoder step: {:.1} ms ({} outs)", t.elapsed().as_secs_f64() * 1000., outs.len());
        }
        Err(e) => println!("encoder run err: {e}"),
    }

    let t = Instant::now();
    for _ in 0..20 {
        let x = Tensor::from_array((vec![1usize, 1], vec![1024i64].into_boxed_slice()))?;
        let _ = dec.run(ort::inputs![x, zf(&[1, 1, 320]), zf(&[1, 1, 320])])?;
    }
    println!("decoder step: {:.2} ms", t.elapsed().as_secs_f64() * 1000. / 20.);
    let t = Instant::now();
    for _ in 0..20 {
        let _ = jnt.run(ort::inputs![zf(&[1, 768, 8]), zf(&[1, 320, 1])])?;
    }
    println!("joint step: {:.2} ms", t.elapsed().as_secs_f64() * 1000. / 20.);
    Ok(())
}
