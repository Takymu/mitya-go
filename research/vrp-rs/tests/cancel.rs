//! A cancel that comes while `vrp solve` is still reading its instance.

use std::fs::File;
use std::io::Write;
use std::process::{Command, Stdio};

#[test]
fn a_cancel_while_the_instance_is_read_still_ends_with_an_answer() {
    let dir = std::env::temp_dir().join(format!("vrp-cancel-{}", std::process::id()));
    std::fs::create_dir_all(&dir).unwrap();
    let instance = dir.join("instance.json");
    let answer = dir.join("answer.json");
    let made = Command::new("mkfifo").arg(&instance).status().unwrap();
    assert!(made.success());
    let mut solver = Command::new(env!("CARGO_BIN_EXE_vrp"))
        .args(["solve", "--threads", "1", "--instance"])
        .arg(&instance)
        .arg("--out")
        .arg(&answer)
        .stdout(Stdio::null())
        .spawn()
        .unwrap();
    let mut reading = File::create(&instance).unwrap();
    let pid = solver.id().to_string();
    let sent = Command::new("kill").args(["-TERM", &pid]).status().unwrap();
    assert!(sent.success());
    reading
        .write_all(include_bytes!("../instances/vocabulary-v1.json"))
        .unwrap();
    drop(reading);
    let status = solver.wait().unwrap();
    let written = std::fs::read_to_string(&answer);
    std::fs::remove_dir_all(&dir).unwrap();
    assert!(status.success(), "{status}");
    assert!(written.unwrap().contains("\"routes\""));
}
