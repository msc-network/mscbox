// mscbox desktop shell.
//
// The heavy lifting stays in the Python service (mscbox serve). This tiny Rust
// binary exists so users get a real .exe/.deb with their own taskbar icon and a
// first-run experience that never requires manual environment setup.
//
// Backend resolution order (first working candidate wins):
//   1. $MSCBOX_BACKEND        explicit command — contributors pointing at a venv
//   2. bundled sidecar        resources/mscbox-server(.exe) next to this binary
//   3. system python          any `python` on PATH whose environment can find
//                             the mscbox package (pip install mscbox users)
//   4. managed environment    a private venv under the data home, created and
//                             kept up to date by `uv` — this is the default
//                             end-user path; it downloads Python + dependencies
//                             once, then runs fully offline afterwards
//
// The window opens immediately on a status page (frontendDist) which polls the
// service and navigates itself once ready. Bootstrap progress is pushed into
// that page live via eval, so multi-GB first-run downloads stay transparent.

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::{
    io::{BufRead, BufReader, Read, Write},
    net::TcpStream,
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    sync::mpsc::{self, Receiver, RecvTimeoutError},
    thread,
    time::{Duration, Instant},
};

const PORT: u16 = 8765;
/// default pip spec installed into the managed environment (mscbox on PyPI)
const DEFAULT_PIP_SPEC: &str = "mscbox[app,ml]";
/// PyTorch's CUDA wheel index — PyPI only serves CPU-only Windows wheels,
/// so GPU machines get this as an extra index to resolve +cu builds instead
const TORCH_CUDA_INDEX: &str = "https://download.pytorch.org/whl/cu128";

/// On Windows, set CREATE_NO_WINDOW so each child process (nvidia-smi, uv,
/// python) doesn't pop its own console terminal when spawned from this
/// GUI-subsystem binary. No-op elsewhere.
#[cfg(windows)]
fn no_console(cmd: Command) -> Command {
    use std::os::windows::process::CommandExt;
    let mut cmd = cmd;
    cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    cmd
}

#[cfg(not(windows))]
fn no_console(cmd: Command) -> Command {
    cmd
}

fn has_nvidia_gpu() -> bool {
    no_console(Command::new("nvidia-smi"))
        .args(["--query-gpu=name", "--format=csv,noheader"])
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
        .map(|s| s.success())
        .unwrap_or(false)
}

fn server_ready() -> bool {
    // an HTTP GET is a stronger signal than a bare TCP connect: uvicorn may be
    // binding the socket before the app finishes mounting routes
    let mut stream = match TcpStream::connect(("127.0.0.1", PORT)) {
        Ok(s) => s,
        Err(_) => return false,
    };
    stream
        .set_read_timeout(Some(Duration::from_millis(500)))
        .ok();
    let req = format!("GET /api/status HTTP/1.1\r\nHost: 127.0.0.1:{PORT}\r\nConnection: close\r\n\r\n");
    stream.write_all(req.as_bytes()).and_then(|_| {
        let mut buf = [0u8; 64];
        let mut n = 0usize;
        while let Ok(k) = stream.read(&mut buf[n..]) {
            if k == 0 { break; }
            n += k;
            if n >= buf.len() { break; }
        }
        if String::from_utf8_lossy(&buf[..n]).starts_with("HTTP/1.1 200") {
            Ok(())
        } else {
            Err(std::io::Error::other("not ready"))
        }
    }).is_ok()
}

/// Is anything accepting TCP connections on the mscbox port?
fn port_busy() -> bool {
    TcpStream::connect(("127.0.0.1", PORT)).is_ok()
}

/// Fetch `/api/status` from whatever listens on the port and extract its
/// `version` field. Returns None when nothing answers or the responder is not
/// an mscbox service (older releases lack the field entirely).
fn port_server_version() -> Option<String> {
    let mut stream = TcpStream::connect(("127.0.0.1", PORT)).ok()?;
    stream.set_read_timeout(Some(Duration::from_millis(800))).ok();
    let req = format!("GET /api/status HTTP/1.1\r\nHost: 127.0.0.1:{PORT}\r\nConnection: close\r\n\r\n");
    stream.write_all(req.as_bytes()).ok()?;
    let mut body = String::new();
    let mut buf = [0u8; 512];
    while body.len() < 4096 {
        match stream.read(&mut buf) {
            Ok(0) => break,
            Ok(n) => body.push_str(&String::from_utf8_lossy(&buf[..n])),
            Err(_) => break,
        }
    }
    let key = "\"version\"";
    let start = body.find(key)? + key.len();
    let colon = body[start..].find(':')? + start;
    let q1 = body[colon..].find('"')? + colon;
    let rest = &body[q1 + 1..];
    let q2 = rest.find('"')?;
    Some(rest[..q2].to_string())
}

/// Kill whatever process is LISTENING on the mscbox port so a stale backend
/// (old app version, leftover dev server, or an unrelated program) cannot keep
/// answering on it. Windows: netstat -ano + taskkill; elsewhere lsof/kill.
fn kill_port_listener(report: &Status) {
    #[cfg(windows)]
    {
        let out = match no_console(Command::new("netstat")).args(["-ano"]).output() {
            Ok(o) => o,
            Err(_) => return,
        };
        let suffix = format!(":{PORT}");
        let mut pids: Vec<String> = vec![];
        for line in String::from_utf8_lossy(&out.stdout).lines() {
            let parts: Vec<&str> = line.split_whitespace().collect();
            if parts.len() == 5 && parts[3] == "LISTENING" && parts[1].ends_with(&suffix) {
                let pid = parts[4].to_string();
                if !pids.contains(&pid) { pids.push(pid); }
            }
        }
        for pid in &pids {
            report.phase("info", &format!("stopping process {pid} on port {PORT}"));
            let _ = no_console(Command::new("taskkill"))
                .args(["/F", "/T", "/PID", pid]).status();
        }
    }
    #[cfg(not(windows))]
    {
        if let Ok(out) = no_console(Command::new("lsof")).args(["-ti", &format!("tcp:{PORT}")]).output() {
            if out.status.success() {
                for pid in String::from_utf8_lossy(&out.stdout).lines().filter(|s| !s.is_empty()) {
                    let _ = no_console(Command::new("kill")).arg(pid).status();
                }
            }
        } else {
            let _ = no_console(Command::new("fuser")).args(["-k", &format!("{PORT}/tcp")]).status();
        }
    }
}

// ---------------------------------------------------------------------------
// data home — mirrors mscbox/paths.py so the shell and service agree on where
// the managed environment lives (MSCBOX_HOME override, then platform dirs)
// ---------------------------------------------------------------------------

fn data_home() -> PathBuf {
    if let Ok(env) = std::env::var("MSCBOX_HOME") {
        return PathBuf::from(shellexpand(&env));
    }
    #[cfg(windows)]
    {
        let base = std::env::var("APPDATA").unwrap_or_else(|_| {
            format!("{}\\AppData\\Roaming", home_dir())
        });
        Path::new(&base).join("mscbox")
    }
    #[cfg(not(windows))]
    {
        let base = std::env::var("XDG_DATA_HOME").unwrap_or_else(|_| {
            format!("{}/.local/share", home_dir())
        });
        Path::new(&base).join("mscbox")
    }
}

fn home_dir() -> String {
    std::env::var("USERPROFILE")
        .or_else(|_| std::env::var("HOME"))
        .unwrap_or_else(|_| ".".into())
}

/// minimal ~ expansion (MSCBOX_HOME=~/music → real path)
fn shellexpand(s: &str) -> String {
    if s.starts_with("~/") || s == "~" {
        format!("{}{}", home_dir(), &s[1..])
    } else {
        s.to_string()
    }
}

// ---------------------------------------------------------------------------
// status reporting into the placeholder page (plus stderr for dev debugging)
// ---------------------------------------------------------------------------

struct Status {
    tx: mpsc::Sender<(String, String)>,
}

impl Status {
    fn phase(&self, phase: &str, msg: &str) {
        eprintln!("mscbox[{phase}]: {msg}");
        let _ = self.tx.send((phase.to_string(), msg.to_string()));
    }
}

fn js_str(s: &str) -> String {
    let mut out = String::with_capacity(s.len() + 2);
    out.push('"');
    for c in s.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => {}
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

// ---------------------------------------------------------------------------
// spawning candidates and waiting for the service to answer
// ---------------------------------------------------------------------------

/// Spawn a backend candidate, teeing its output into <home>/logs/server.log so
/// startup failures are debuggable after the fact (release builds have no console).
fn spawn_and_wait(
    cmd: &mut Command,
    report: &Status,
    ready_timeout: Duration,
) -> Option<Child> {
    let log_path = data_home().join("logs").join("server.log");
    if let Some(parent) = log_path.parent() {
        let _ = std::fs::create_dir_all(parent);
    }
    fn log_stdio(path: &Path) -> Stdio {
        std::fs::OpenOptions::new().create(true).append(true).open(path)
            .map(Stdio::from)
            .unwrap_or_else(|_| Stdio::null())
    }
    cmd.stdout(log_stdio(&log_path));
    cmd.stderr(log_stdio(&log_path));
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW — no terminal per backend
    }
    let mut child = match cmd.spawn() {
        Ok(c) => c,
        Err(e) => {
            report.phase("warn", &format!("could not start process: {e}"));
            return None;
        }
    };
    let deadline = Instant::now() + ready_timeout;
    while !server_ready() {
        if Instant::now() > deadline {
            // distinguish "slow start" from "died instantly"
            match child.try_wait() {
                Ok(Some(status)) => report.phase(
                    "warn",
                    &format!("backend exited early ({status}) — see logs/server.log"),
                ),
                _ => {}
            }
            return Some(child); // caller re-checks readiness and may fall through
        }
        thread::sleep(Duration::from_millis(400));
    }
    Some(child)
}

fn quick_health(py: &Path, report: &Status) -> bool {
    // cheap check: package AND its web deps importable in this interpreter
    // (no torch import). The probe runs from a neutral cwd so an accidental
    // source tree in the caller's working directory can't fake a healthy
    // install; checking fastapi too avoids interpreters missing web deps.
    let ok = no_console(Command::new(py))
        .current_dir(std::env::temp_dir())
        .args([
            "-c",
            "import importlib.util as u, sys; sys.exit(0 if all(u.find_spec(m) for m in ('mscbox','fastapi')) else 1)",
        ])
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
        .map(|s| s.success())
        .unwrap_or(false);
    if ok {
        report.phase("info", &format!("using system python: {}", py.display()));
    }
    ok
}

// ---------------------------------------------------------------------------
// managed environment (uv) — the default end-user path
// ---------------------------------------------------------------------------

fn find_uv(report: &Status) -> Option<PathBuf> {
    if let Ok(env) = std::env::var("MSCBOX_UV") {
        let p = PathBuf::from(shellexpand(&env));
        if p.is_file() { return Some(p); }
    }
    if let Ok(exe) = std::env::current_exe() {
        for name in ["uv.exe", "uv"] {
            // next to the app binary, or beside it in a resources/ folder
            for cand in [exe.with_file_name(name), exe.parent()?.join("resources").join(name)] {
                if cand.is_file() { return Some(cand); }
            }
        }
    }
    // last resort: uv already on PATH (common for contributors)
    let probe = no_console(Command::new(if cfg!(windows) { "uv.exe" } else { "uv" }))
        .arg("--version").stdout(Stdio::null()).stderr(Stdio::null()).status();
    if let Ok(s) = probe {
        if s.success() { return Some(PathBuf::from("uv")); }
    }
    report.phase(
        "error",
        "the `uv` helper is missing — reinstall mscbox or set MSCBOX_UV to a uv binary",
    );
    None
}

/// run uv, forwarding interesting output lines into the status page
fn run_uv(uv: &Path, args: &[&str], report: &Status) -> Result<(), String> {
    let mut child = no_console(Command::new(uv))
        .args(args)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| format!("failed to run uv: {e}"))?;
    let stdout = child.stdout.take().expect("piped");
    let stderr = child.stderr.take().expect("piped");

    // forward stderr on a helper thread; filter stdout for useful progress lines
    let (etx, erx): (mpsc::Sender<String>, Receiver<String>) = mpsc::channel();
    thread::spawn(move || {
        let mut acc = String::new();
        for line in BufReader::new(stderr).lines() {
            match line {
                Ok(l) => { acc.push_str(&l); acc.push('\n'); }
                Err(_) => break,
            }
        }
        let _ = etx.send(acc.trim().to_string());
    });

    let mut tail: Vec<String> = vec![]; // keep last stderr-ish lines for error reports
    for line in BufReader::new(stdout).lines() {
        let line = match line { Ok(l) => l, Err(_) => break };
        let interesting = ["Installing", "Installed", "Downloading", "Preparing",
                           "Resolved", "Created", "Audited", "Uninstalled", "+ ", "- "]
            .iter().any(|k| line.contains(k));
        if interesting {
            report.phase("info", &line);
        }
        tail.push(line.clone());
        if tail.len() > 30 { tail.remove(0); }
    }
    let status = child.wait().map_err(|e| format!("uv failed to exit: {e}"))?;
    let err_tail = erx.recv_timeout(Duration::from_secs(5)).unwrap_or_default();
    if !status.success() {
        let detail = if err_tail.is_empty() { tail.join("\n") } else { err_tail };
        let mut chars: Vec<char> = detail.chars().collect();
        if chars.len() > 600 {
            chars = chars[chars.len() - 600..].to_vec();
        }
        return Err(chars.into_iter().collect());
    }
    Ok(())
}

fn managed_env(report: &Status) -> Option<Child> {
    let uv = find_uv(report)?;
    let home = data_home();
    let env_dir = home.join("env");
    let py = env_dir.join(if cfg!(windows) { "Scripts\\python.exe" } else { "bin/python" });
    let marker = env_dir.join(".mscbox-ready");
    // the desktop app version this environment was last refreshed for — when a
    // new installer ships, the fast path is skipped so `uv pip install` refreshes
    // the Python package to whatever is newest on PyPI (cached, usually seconds)
    let app_ver = env!("CARGO_PKG_VERSION");
    let marker_current = std::fs::read_to_string(&marker)
        .map(|c| c.contains(&format!("app={app_ver}")))
        .unwrap_or(false);

    // fast path: previously bootstrapped for THIS app version → offline start, no checks
    if marker_current && py.is_file() {
        report.phase("info", "starting managed environment…");
        let mut cmd = Command::new(&py);
        cmd.arg("-m").arg("mscbox").arg("serve")
            .arg("--port").arg(PORT.to_string()).arg("--no-browser");
        return spawn_and_wait(&mut cmd, report, Duration::from_secs(120));
    }
    if marker.is_file() && py.is_file() {
        report.phase("info", "new mscbox version — refreshing your environment…");
    }

    // create the venv (uv fetches a matching CPython automatically if needed)
    if !py.is_file() {
        report.phase("info", "first run — setting up your mscbox environment…");
        let py_ver = std::env::var("MSCBOX_PYTHON").unwrap_or_else(|_| "3.11".into());
        if let Err(e) = run_uv(&uv, &["venv", &env_dir.to_string_lossy(), "--python", &py_ver], report) {
            report.phase("error", &format!("environment setup failed: {e}"));
            return None;
        }
    }

    // install (or refresh) the package spec — uv is idempotent and cached, so a
    // satisfied environment resolves in under a second
    let spec = std::env::var("MSCBOX_PIP").unwrap_or_else(|_| DEFAULT_PIP_SPEC.to_string());
    report.phase("info", &format!("installing {spec} (one-time download, then offline)…"));
    // allow extra uv flags inside the spec (split on whitespace), and add the
    // PyTorch CUDA index when an NVIDIA GPU is present unless the user already
    // chose their own index via MSCBOX_PIP
    let mut args: Vec<String> = vec![
        "pip".into(),
        "install".into(),
        "--python".into(),
        py.to_string_lossy().to_string(),
    ];
    // force mscbox itself to upgrade — an older version already in the env
    // would otherwise "satisfy" the unpinned spec and be kept forever, which
    // is exactly how a stale 0.1.0 survived several app releases.
    args.push("-P".into());
    args.push("mscbox".into());
    if has_nvidia_gpu() && !spec.contains("index-url") {
        report.phase("info", "NVIDIA GPU detected — using PyTorch CUDA wheels");
        args.push("--extra-index-url".into());
        args.push(TORCH_CUDA_INDEX.into());
    }
    args.extend(spec.split_whitespace().map(String::from));
    let arg_refs: Vec<&str> = args.iter().map(|s| s.as_str()).collect();
    if let Err(e) = run_uv(&uv, &arg_refs, report) {
        // a previously-working env may have been damaged — retry once from marker state
        let _ = std::fs::remove_file(&marker);
        report.phase("error", &format!("dependency install failed: {e}"));
        report.phase(
            "hint",
            "full output is in <data home>\\logs\\server.log — the package spec can be \
             overridden with MSCBOX_PIP (see docs/installation.md)",
        );
        return None;
    }

    let mut cmd = Command::new(&py);
    cmd.arg("-m").arg("mscbox").arg("serve")
        .arg("--port").arg(PORT.to_string()).arg("--no-browser");
    report.phase("info", &format!("spawning {} -m mscbox serve", py.display()));
    match spawn_and_wait(&mut cmd, report, Duration::from_secs(120)) {
        Some(child) if server_ready() => {
            let _ = std::fs::write(&marker, format!("spec={spec}\napp={app_ver}\n"));
            report.phase("info", "environment ready — starting mscbox…");
            Some(child)
        }
        Some(mut child) => {
            let _ = child.kill();
            report.phase("error", "the managed environment started but did not answer in time");
            None
        }
        None => None,
    }
}

// ---------------------------------------------------------------------------
// full resolution chain — runs on a background thread after the window opens
// ---------------------------------------------------------------------------

/// Outcome of backend resolution: either we own a freshly spawned child, or an
/// up-to-date server was already running on the port and we attach to it.
enum Resolution {
    Attached,
    Spawned(Child),
    Failed,
}

fn resolve_backend(report: &Status) -> Resolution {
    // 0. something may already own the port from an earlier run — a stale
    //    backend answering there would otherwise masquerade as "ready" forever
    //    and serve mismatched UI/code. Same version ⇒ attach; else replace.
    if port_busy() {
        let expected = env!("CARGO_PKG_VERSION");
        match port_server_version() {
            Some(v) if v == expected => {
                report.phase(
                    "info",
                    &format!("mscbox {v} is already running on port {PORT} — using it"),
                );
                return Resolution::Attached;
            }
            Some(v) => report.phase(
                "warn",
                &format!("stale mscbox {v} is holding port {PORT} — replacing it"),
            ),
            None => report.phase(
                "info",
                &format!("port {PORT} is busy — clearing it before starting"),
            ),
        }
        kill_port_listener(&report);
        let deadline = Instant::now() + Duration::from_secs(10);
        while port_busy() {
            if Instant::now() > deadline {
                report.phase("warn", "the port did not free up in time — continuing anyway");
                break;
            }
            thread::sleep(Duration::from_millis(300));
        }
    }

    // 1. explicit override wins
    if let Ok(cmd) = std::env::var("MSCBOX_BACKEND") {
        report.phase("info", &format!("using backend from $MSCBOX_BACKEND: {cmd}"));
        let mut parts: Vec<String> = cmd.split_whitespace().map(String::from).collect();
        // convenience: allow "python -m mscbox" without an explicit subcommand
        const SUBCOMMANDS: &[&str] = &["scan", "stats", "prepare", "tokenize", "adapters", "train", "serve"];
        if !parts.iter().any(|a| SUBCOMMANDS.contains(&a.as_str())) {
            parts.push("serve".into());
        }
        if let Some(prog) = parts.first() {
            let prog = prog.clone();
            let mut c = Command::new(prog);
            c.args(&parts[1..]).arg("--port").arg(PORT.to_string()).arg("--no-browser");
            if let Some(child) = spawn_and_wait(&mut c, report, Duration::from_secs(90)) {
                if server_ready() { return Resolution::Spawned(child); }
                report.phase("warn", "MSCBOX_BACKEND did not answer — falling through");
            }
        }
    }

    // 2. bundled sidecar (future "full" releases ship one next to the binary)
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            let sidecar = dir.join(if cfg!(windows) { "mscbox-server.exe" } else { "mscbox-server" });
            if sidecar.is_file() {
                report.phase("info", "starting bundled backend…");
                let mut c = Command::new(&sidecar);
                c.arg("--port").arg(PORT.to_string()).arg("--no-browser");
                if let Some(child) = spawn_and_wait(&mut c, report, Duration::from_secs(120)) {
                    if server_ready() { return Resolution::Spawned(child); }
                    report.phase("warn", "bundled backend did not answer — falling through");
                }
            }
        }
    }

    // 3. system python with a healthy mscbox install
    for name in ["python", "python3"] {
        if let Ok(out) = no_console(Command::new(name)).arg("--version").output() {
            if out.status.success() {
                let py = PathBuf::from(name);
                if quick_health(&py, report) {
                    let mut c = Command::new(&py);
                    c.arg("-m").arg("mscbox").arg("serve")
                        .arg("--port").arg(PORT.to_string()).arg("--no-browser");
                    if let Some(child) = spawn_and_wait(&mut c, report, Duration::from_secs(90)) {
                        if server_ready() { return Resolution::Spawned(child); }
                        report.phase("warn", "system python did not answer — falling through");
                    }
                }
            }
        }
    }

    // 4. managed uv environment (the default for end users)
    match managed_env(report) {
        Some(child) => Resolution::Spawned(child),
        None => Resolution::Failed,
    }
}

// ---------------------------------------------------------------------------

struct BackendChild(std::sync::Mutex<Option<Child>>);

/// Open an http(s) URL in the user's default browser. The UI is served from a
/// remote origin inside the webview, where target="_blank" links do nothing on
/// their own — the frontend routes external clicks through this command.
#[tauri::command]
fn open_external(url: String) -> Result<(), String> {
    if !(url.starts_with("http://") || url.starts_with("https://")) {
        return Err(format!("refusing to open non-http URL: {url}"));
    }
    #[cfg(windows)]
    {
        let mut c = no_console(Command::new("rundll32.exe"));
        c.args(["url.dll,FileProtocolHandler", &url]);
        c.spawn().map_err(|e| format!("open failed: {e}"))?;
    }
    #[cfg(target_os = "macos")]
    {
        Command::new("open").arg(&url)
            .spawn().map_err(|e| format!("open failed: {e}"))?;
    }
    #[cfg(all(unix, not(target_os = "macos")))]
    {
        no_console(Command::new("xdg-open")).arg(&url)
            .spawn().map_err(|e| format!("open failed: {e}"))?;
    }
    Ok(())
}

fn main() {
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![open_external])
        .setup(|app| {
            use tauri::Manager;
            let win = app.get_webview_window("main")
                .expect("mscbox: no main window");

            // forward bootstrap status lines into the placeholder page
            let (tx, rx): (mpsc::Sender<(String, String)>, Receiver<(String, String)>) = mpsc::channel();
            let status_win = win.clone();
            thread::spawn(move || {
                loop {
                    match rx.recv_timeout(Duration::from_millis(500)) {
                        Ok((phase, msg)) => {
                            let js = format!(
                                "window.mscboxProgress && window.mscboxProgress({},{})",
                                js_str(&phase), js_str(&msg));
                            let _ = status_win.eval(&js);
                        }
                        Err(RecvTimeoutError::Timeout) => continue,
                        Err(RecvTimeoutError::Disconnected) => break,
                    }
                }
            });

            // resolve + start the backend off the main thread so the window paints;
            // the finished child is stored in managed state and killed on exit
            app.manage(BackendChild(std::sync::Mutex::new(None)));
            let handle = app.handle().clone();
            thread::spawn(move || {
                let report = Status { tx };
                match resolve_backend(&report) {
                    Resolution::Attached => {} // server already running; nothing to own
                    Resolution::Spawned(child) => {
                        if let Ok(mut guard) = handle.state::<BackendChild>().0.lock() {
                            *guard = Some(child);
                        }
                    }
                    Resolution::Failed => report.phase(
                        "error",
                        "no backend could be started — see the messages above",),
                }
            });
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("mscbox: failed to start desktop shell")
        .run(|app, event| {
            use tauri::Manager;
            if let tauri::RunEvent::Exit = event {
                if let Some(state) = app.try_state::<BackendChild>() {
                    if let Ok(mut guard) = state.0.lock() {
                        if let Some(child) = guard.as_mut() {
                            let _ = child.kill();
                        }
                    }
                }
            }
        });
}