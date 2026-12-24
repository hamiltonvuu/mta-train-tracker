// Generates Rust types from the same proto file the other servers use.
fn main() -> std::io::Result<()> {
    println!("cargo:rerun-if-changed=../proto/gtfs-realtime.proto");
    // sqlx::migrate! embeds these.
    println!("cargo:rerun-if-changed=../database/migrations");
    prost_build::compile_protos(&["../proto/gtfs-realtime.proto"], &["../proto"])
}
