fn main() {
    println!("cargo:rerun-if-env-changed=BIVOX_VERSION");
    println!("cargo:rerun-if-changed=../.git/HEAD");

    let ver = std::env::var("BIVOX_VERSION").ok().or_else(|| {
        std::process::Command::new("git")
            .args(["describe", "--tags", "--always"])
            .output()
            .ok()
            .and_then(|o| String::from_utf8(o.stdout).ok())
            .map(|s| s.trim().trim_start_matches('v').to_string())
    }).unwrap_or_else(|| "0.2.26".into());

    println!("cargo:rustc-env=BIVOX_APP_VERSION={ver}");
}
