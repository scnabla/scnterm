//! ScnTerm 本地常用目录：为本机交互式 Shell 提供编辑器按键和窗格专用的请求路径。
use crate::pane::PaneId;
use portable_pty::CommandBuilder;
use std::path::{Path, PathBuf};

pub const POSIX_HOOK: &str = include_str!("posix.sh");
pub const READY: &str = "SCNTERM_LOCAL_DIRECTORY_PID";
pub const REPLY: &str = "SCNTERM_LOCAL_DIRECTORY_REPLY";
pub const KEYS: &[u8] = b"\x18\x07";

pub enum Shell {
    Bash,
    Zsh,
    PowerShell,
}

impl Shell {
    pub fn from_executable(exe: &Path) -> Option<Self> {
        match exe.file_stem()?.to_str()?.to_ascii_lowercase().as_str() {
            "bash" if cfg!(unix) => Some(Self::Bash),
            "zsh" if cfg!(unix) => Some(Self::Zsh),
            "pwsh" | "powershell" => Some(Self::PowerShell),
            _ => None,
        }
    }
}

pub fn request_path(pane_id: PaneId) -> PathBuf {
    // 区分不同时间启动的 GUI，即使系统复用了进程号，也不读取异常退出前的请求。
    static START: std::sync::LazyLock<u128> = std::sync::LazyLock::new(|| {
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap_or_default()
            .as_nanos()
    });
    config::RUNTIME_DIR.join(format!(
        "directory-{}-{}-{pane_id}",
        std::process::id(),
        *START
    ))
}

pub fn prepare(cmd: &mut CommandBuilder, pane_id: PaneId) {
    let default = cmd.get_shell();
    let exe = cmd
        .get_argv()
        .first()
        .map(Path::new)
        .unwrap_or(Path::new(&default));
    let Some(shell) = Shell::from_executable(exe) else {
        return;
    };
    cmd.env("SCNTERM_DIRECTORY_REQUEST", request_path(pane_id));
    match shell {
        Shell::Bash => {
            // PROMPT_COMMAND 只由交互式 Bash 执行；保留原命令读取上一条退出状态的顺序。
            let old = cmd
                .get_env("PROMPT_COMMAND")
                .and_then(|v| v.to_str())
                .unwrap_or("");
            let init = format!(
                "if [[ \"${{__scnterm_directory_pid-}}\" != \"$$\" ]]; then\n{POSIX_HOOK}\nfi"
            );
            cmd.env(
                "PROMPT_COMMAND",
                if old.is_empty() {
                    init
                } else {
                    format!("{old}\n{init}")
                },
            );
        }
        Shell::PowerShell => {
            // 只为打开交互窗口追加初始化，不改变 -File、-Command 等调用的参数与退出行为。
            if cmd.get_argv().iter().skip(1).any(|arg| {
                let arg = arg.to_string_lossy();
                !arg.eq_ignore_ascii_case("-NoLogo") && !arg.eq_ignore_ascii_case("-NoProfile")
            }) {
                return;
            }
            if cmd.is_default_prog() {
                cmd.replace_default_prog([default]);
            }
            // -EncodedCommand 接收 UTF-16LE；脚本作为程序资源传入，路径只走请求文件。
            use base64::Engine;
            let script: Vec<u8> = include_str!("powershell.ps1")
                .encode_utf16()
                .flat_map(u16::to_le_bytes)
                .collect();
            let encoded = base64::engine::general_purpose::STANDARD.encode(script);
            cmd.args(["-NoExit", "-EncodedCommand", &encoded]);
        }
        // Zsh 在用户的 .zshrc 中启用按键，保留 ZDOTDIR 和登录脚本的原有行为。
        Shell::Zsh => {}
    }
}
