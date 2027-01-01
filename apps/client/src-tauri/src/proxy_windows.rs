use sha2::{Digest, Sha256};
use std::{
    fs::OpenOptions,
    io::{self, Write},
    net::TcpListener,
    os::windows::{
        fs::OpenOptionsExt,
        io::{AsHandle, AsRawHandle, FromRawHandle, OwnedHandle},
        process::CommandExt,
    },
    process::{Child, Command, Stdio},
    sync::Mutex,
};
use tauri::Manager;
use windows_sys::Win32::System::JobObjects::*;

struct Session {
    child: Child,
    port: u16,
    _job: OwnedHandle,
    tunnel: Option<OwnedHandle>,
    started: std::time::Instant,
    sample: Option<(std::time::Instant, u64, u64)>,
    system: Option<super::system_proxy::Guard>,
}
static SESSION: Mutex<Option<Session>> = Mutex::new(None);

fn counters(pid: u32) -> Option<(u64, u64)> {
    use windows_sys::Win32::NetworkManagement::IpHelper::*;
    let mut row = MIB_IF_ROW2::default();
    let alias: Vec<u16> = format!("PloomVPN-{pid}")
        .encode_utf16()
        .chain([0])
        .collect();
    unsafe {
        if ConvertInterfaceAliasToLuid(alias.as_ptr(), &mut row.InterfaceLuid) != 0
            || GetIfEntry2(&mut row) != 0
        {
            return None;
        }
    }
    Some((row.OutOctets, row.InOctets))
}

fn job() -> Result<OwnedHandle, String> {
    unsafe {
        let raw = CreateJobObjectW(std::ptr::null(), std::ptr::null());
        if raw.is_null() {
            return Err("supervisor".into());
        }
        let owner = OwnedHandle::from_raw_handle(raw);
        let mut limits = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
        limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        if SetInformationJobObject(
            raw,
            JobObjectExtendedLimitInformation,
            (&limits as *const JOBOBJECT_EXTENDED_LIMIT_INFORMATION).cast(),
            std::mem::size_of_val(&limits) as u32,
        ) == 0
        {
            return Err("supervisor".into());
        }
        Ok(owner)
    }
}

#[tauri::command]
pub async fn proxy_start(
    app: tauri::AppHandle,
    raw: String,
    lan_endpoint: Option<String>,
    system: Option<bool>,
    tun: Option<bool>,
) -> Result<(), String> {
    let out = super::connection::outbound(&raw, lan_endpoint).await?;
    tauri::async_runtime::spawn_blocking(move || {
        start(&app, out, system.unwrap_or(false), tun.unwrap_or(false))
    })
    .await
    .map_err(|_| "worker")?
}

// Only a fixed, digest-pinned supervisor can cross the UAC boundary.
fn elevate(
    dir: &std::path::Path,
    pid: u32,
    port: u16,
    endpoint: std::net::IpAddr,
) -> Result<OwnedHandle, String> {
    use std::os::windows::ffi::OsStrExt;
    use windows_sys::Win32::UI::Shell::*;
    let path = dir.join("ploom-tun.exe");
    let mut file = OpenOptions::new()
        .read(true)
        .share_mode(1)
        .open(&path)
        .map_err(|_| "helper")?;
    let mut hash = Sha256::new();
    io::copy(&mut file, &mut hash).map_err(|_| "integrity")?;
    if Some(format!("{:x}", hash.finalize()).as_str()) != option_env!("PLOOM_TUN_SHA256") {
        return Err("integrity".into());
    }
    let scope = if cfg!(debug_assertions) && std::env::var_os("PLOOM_TEST_ROUTE").is_some() {
        "fixture"
    } else {
        "global"
    };
    let exe: Vec<u16> = path.as_os_str().encode_wide().chain([0]).collect();
    let args: Vec<u16> = format!("{pid} {port} {endpoint} {scope}")
        .encode_utf16()
        .chain([0])
        .collect();
    let verb: Vec<u16> = "runas".encode_utf16().chain([0]).collect();
    unsafe {
        let mut info: SHELLEXECUTEINFOW = std::mem::zeroed();
        info.cbSize = std::mem::size_of_val(&info) as u32;
        info.fMask = SEE_MASK_NOCLOSEPROCESS | SEE_MASK_NOASYNC;
        info.lpVerb = verb.as_ptr();
        info.lpFile = exe.as_ptr();
        info.lpParameters = args.as_ptr();
        if ShellExecuteExW(&mut info) == 0 || info.hProcess.is_null() {
            return Err("elevation".into());
        }
        Ok(OwnedHandle::from_raw_handle(info.hProcess))
    }
}

fn start(
    app: &tauri::AppHandle,
    out: serde_json::Value,
    system: bool,
    tun: bool,
) -> Result<(), String> {
    if tun && std::net::UdpSocket::bind(("172.29.89.1", 0)).is_ok() {
        return Err("conflict".into());
    }
    if system && tun {
        return Err("mode".into());
    }
    let endpoint = out["server"]
        .as_str()
        .ok_or("address")?
        .parse::<std::net::IpAddr>()
        .map_err(|_| "address")?;
    let expected = option_env!("PLOOM_CORE_SHA256").ok_or("unavailable")?;
    let path = app
        .path()
        .resource_dir()
        .map_err(|_| "resources")?
        .join("engine")
        .join("sing-box.exe");
    let mut file = OpenOptions::new()
        .read(true)
        .share_mode(1)
        .open(&path)
        .map_err(|_| "unavailable")?;
    let mut hash = Sha256::new();
    io::copy(&mut file, &mut hash).map_err(|_| "integrity")?;
    if format!("{:x}", hash.finalize()) != expected {
        return Err("integrity".into());
    }
    let mut slot = SESSION.lock().map_err(|_| "state")?;
    if let Some(old) = slot.as_mut() {
        if old.child.try_wait().map_err(|_| "state")?.is_none() {
            return Err("busy".into());
        }
    }
    let port = TcpListener::bind(("127.0.0.1", 0))
        .map_err(|_| "port")?
        .local_addr()
        .map_err(|_| "port")?
        .port();
    let config = serde_json::json!({"log":{"disabled":true},"inbounds":[{"type":"mixed","listen":"127.0.0.1","listen_port":port}],"outbounds":[out]});
    let owner = job()?;
    let mut child = Command::new(&path)
        .args(["run", "-c", "stdin"])
        .current_dir(path.parent().unwrap())
        .creation_flags(0x08000000)
        .stdin(Stdio::piped())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|_| "launch")?;
    if unsafe { AssignProcessToJobObject(owner.as_raw_handle(), child.as_raw_handle()) } == 0 {
        let _ = child.kill();
        let _ = child.wait();
        return Err("supervisor".into());
    }
    let mut input = child.stdin.take().ok_or("pipe")?;
    input
        .write_all(config.to_string().as_bytes())
        .map_err(|_| "launch")?;
    drop(input);
    let mut ready = false;
    for _ in 0..80 {
        if child.try_wait().map_err(|_| "state")?.is_some() {
            return Err("launch".into());
        }
        if std::net::TcpStream::connect(("127.0.0.1", port)).is_ok() {
            ready = true;
            break;
        }
        std::thread::sleep(std::time::Duration::from_millis(25));
    }
    if !ready {
        return Err("launch".into());
    }
    let system = if system {
        Some(super::system_proxy::Guard::start(port).map_err(|_| "system proxy")?)
    } else {
        None
    };
    if system.is_some() {
        // A suspended WebView cannot poll proxy_state. Keep a kernel handle so
        // cleanup follows this exact core process even if the user closes its tab.
        let handle = child
            .as_handle()
            .try_clone_to_owned()
            .map_err(|_| "supervisor")?;
        let pid = child.id();
        std::thread::Builder::new()
            .name("ploom-core-exit".into())
            .spawn(move || {
                use windows_sys::Win32::System::Threading::{WaitForSingleObject, INFINITE};
                if unsafe { WaitForSingleObject(handle.as_raw_handle(), INFINITE) } == 0 {
                    if let Ok(mut slot) = SESSION.lock() {
                        if let Some(session) =
                            slot.as_mut().filter(|session| session.child.id() == pid)
                        {
                            drop(session.system.take());
                        }
                    }
                }
            })
            .map_err(|_| "supervisor")?;
    }
    let tunnel = if tun {
        if counters(child.id()).is_some() {
            return Err("conflict".into());
        }
        Some(elevate(
            path.parent().ok_or("path")?,
            child.id(),
            port,
            endpoint,
        )?)
    } else {
        None
    };
    *slot = Some(Session {
        started: std::time::Instant::now(),
        sample: None,
        tunnel,
        system,
        child,
        port,
        _job: owner,
    });
    Ok(())
}
#[tauri::command]
pub fn proxy_stop() -> Result<(), String> {
    let mut slot = SESSION.lock().map_err(|_| "state")?;
    if let Some(mut s) = slot.take() {
        drop(s._job);
        s.child.wait().map_err(|_| "stop")?;
        if let Some(handle) = s.tunnel {
            if unsafe {
                windows_sys::Win32::System::Threading::WaitForSingleObject(
                    handle.as_raw_handle(),
                    5000,
                )
            } != 0
            {
                return Err("cleanup".into());
            }
        }
    }
    Ok(())
}
#[tauri::command]
pub fn proxy_state() -> Result<serde_json::Value, String> {
    let mut slot = SESSION.lock().map_err(|_| "state")?;
    if let Some(s) = slot.as_mut() {
        if s.child.try_wait().map_err(|_| "state")?.is_none() {
            let mut state = "local-process";
            let mut traffic = None;
            if let Some(handle) = &s.tunnel {
                let current = counters(s.child.id())
                    .filter(|_| std::net::UdpSocket::bind(("172.29.89.1", 0)).is_ok());
                if unsafe {
                    windows_sys::Win32::System::Threading::WaitForSingleObject(
                        handle.as_raw_handle(),
                        0,
                    )
                } == 0
                    || s.started.elapsed().as_secs() > 90 && current.is_none()
                {
                    *slot = None;
                    return Ok(serde_json::json!({"state":"error"}));
                }
                state = if let Some((tx, rx)) = current {
                    let now = std::time::Instant::now();
                    if let Some((at, up, down)) = s.sample {
                        let seconds = now.duration_since(at).as_secs_f64();
                        if seconds >= 0.5 {
                            traffic = Some([
                                tx,
                                rx,
                                (tx.saturating_sub(up) as f64 / seconds) as u64,
                                (rx.saturating_sub(down) as f64 / seconds) as u64,
                                s.started.elapsed().as_secs(),
                            ]);
                            s.sample = Some((now, tx, rx));
                        }
                    } else {
                        s.sample = Some((now, tx, rx));
                    }

                    "tunnel-open"
                } else {
                    "starting"
                };
            }
            return Ok(
                serde_json::json!({"state":state,"traffic":traffic,"system":s.system.is_some(),"port":s.port,"elapsed":s.started.elapsed().as_secs()}),
            );
        }
        *slot = None;
        return Ok(serde_json::json!({"state":"error"}));
    }
    Ok(
        serde_json::json!({"state":if option_env!("PLOOM_CORE_SHA256").is_some() {"idle"} else {"unavailable"}}),
    )
}

#[tauri::command]
pub async fn proxy_probe() -> Result<u64, String> {
    let (port, tun) = {
        let mut slot = SESSION.lock().map_err(|_| "state")?;
        let session = slot.as_mut().ok_or("offline")?;
        if session.child.try_wait().map_err(|_| "state")?.is_some() {
            return Err("offline".into());
        }
        (session.port, session.tunnel.is_some())
    };
    let builder = subscription_http::Client::builder();
    let client = if tun {
        builder
            .no_proxy()
            .local_address(std::net::IpAddr::V4(std::net::Ipv4Addr::new(
                172, 29, 89, 1,
            )))
    } else {
        builder.proxy(
            subscription_http::Proxy::all(format!("http://127.0.0.1:{port}"))
                .map_err(|_| "proxy")?,
        )
    }
    .redirect(subscription_http::redirect::Policy::none())
    .timeout(std::time::Duration::from_secs(8))
    .build()
    .map_err(|_| "client")?;
    let start = std::time::Instant::now();
    let res = client
        .get("https://connectivitycheck.gstatic.com/generate_204")
        .send()
        .await
        .map_err(|e| if e.is_timeout() { "timeout" } else { "network" })?;
    if res.status().as_u16() != 204 {
        return Err("response".into());
    }
    Ok(start.elapsed().as_millis() as u64)
}
