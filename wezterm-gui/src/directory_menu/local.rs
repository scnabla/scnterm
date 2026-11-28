//! ScnTerm 本地目录菜单：核对当前窗格的 Shell，通过行编辑器读取或切换工作目录。
use super::storage::{validate_entry, LOCAL_KEY};
use anyhow::{bail, ensure, Context};
use mux::local_directory::{request_path, Shell, KEYS, READY, REPLY};
use mux::pane::{CachePolicy, Pane};
use std::io::Write;
use std::time::{Duration, Instant};

pub fn request(pane: &dyn Pane, target: Option<&str>) -> anyhow::Result<String> {
    super::check_pane(pane)?;
    if let Some(path) = target {
        validate_entry(LOCAL_KEY, path)?;
    }
    let process = pane
        .get_foreground_process_info(CachePolicy::FetchImmediate)
        .context("无法识别当前程序，请回到本地 Shell 提示符")?;
    let shell = Shell::from_executable(&process.executable)
        .context("当前程序未适配常用目录，请回到本地 Shell 提示符")?;
    let ready = pane.copy_user_vars();
    ensure!(
        ready.get(READY) == Some(&process.pid.to_string()),
        "{}",
        if matches!(shell, Shell::Bash | Shell::Zsh) {
            "目录按键未启用，请执行 source <(wezterm directory-shell-integration)"
        } else {
            "目录按键未启用，请确认 PowerShell 已加载 PSReadLine"
        }
    );

    let path = request_path(pane.pane_id());
    config::create_user_owned_dirs(&config::RUNTIME_DIR)?;
    let token = format!("{:016x}{:016x}", fastrand::u64(..), fastrand::u64(..));
    let mut file = tempfile::NamedTempFile::new_in(&*config::RUNTIME_DIR)?;
    writeln!(file, "{token}\n{}", target.unwrap_or(""))?;
    // 完整写好再公布路径。保护同一窗格的并发操作，退出时由 TempPath 清理。
    file.into_temp_path()
        .persist_noclobber(&path)
        .context("无法提交目录操作，请关闭同一窗格的其他目录菜单后重试")?;
    // persist_noclobber 转移文件所有权，重新托管到本次操作作用域。
    let _cleanup = tempfile::TempPath::try_from_path(&path)?;
    pane.writer()
        .write_all(KEYS)
        .context("无法通知本地 Shell")?;
    let deadline = Instant::now() + Duration::from_secs(4);
    loop {
        super::check_pane(pane)?;
        if let Some(reply) = pane.copy_user_vars().get(REPLY) {
            if let Some((id, result)) = reply.split_once(':') {
                if id == token {
                    let cwd = result
                        .strip_prefix("ok:")
                        .context("本地 Shell 无法访问此目录")?;
                    validate_entry(LOCAL_KEY, cwd)?;
                    return Ok(cwd.to_owned());
                }
            }
        }
        if Instant::now() >= deadline {
            bail!("本地 Shell 未响应，请回到命令提示符后重试");
        }
        std::thread::sleep(Duration::from_millis(25));
    }
}
