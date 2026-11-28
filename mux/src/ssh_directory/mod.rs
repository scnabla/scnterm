//! ScnTerm SSH 常用目录：为受支持的交互式 Shell 准备会话脚本，通过独立通道传递路径。
use anyhow::{ensure, Context};
use portable_pty::CommandBuilder;
use smol::io::{AsyncReadExt, AsyncWriteExt};
use std::time::Duration;
use wezterm_ssh::Session;

const HOOK: &str = include_str!("hook.sh");

fn shell_name(exe: &str) -> Option<&str> {
    match exe.rsplit('/').next()? {
        name @ ("bash" | "zsh") => Some(name),
        _ => None,
    }
}

pub fn interactive_command(cmd: &CommandBuilder) -> Option<String> {
    let mut args = cmd.get_argv().iter().map(|a| a.to_str());
    let exe = args.next()??;
    let shell = shell_name(exe)?;
    let flags = args.collect::<Option<Vec<_>>>()?;
    if !flags.iter().all(|f| {
        matches!(*f, "-i" | "-l" | "-li" | "-il" | "--login")
            || (shell == "bash" && matches!(*f, "--norc" | "--noprofile"))
    }) {
        return None;
    }
    Some(launch(shell, &cmd.as_unix_command_line().ok()?))
}

fn launch(shell: &str, command: &str) -> String {
    if shell == "bash" {
        let init = format!("if [[ \"${{__scnterm_ssh_installed-}}\" != \"$$\" ]]; then\n{HOOK}\n__scnterm_ssh_install\nelse\n__scnterm_ssh_ready\nfi");
        let script = format!(
            "PROMPT_COMMAND=\"${{PROMPT_COMMAND:+$PROMPT_COMMAND
}}\"{}; export PROMPT_COMMAND; exec \"$@\"",
            shell_words::quote(&init)
        );
        return format!("sh -c {} scnterm {command}", shell_words::quote(&script));
    }
    let zshenv = format!("{}\n{HOOK}\n__scnterm_ssh_first_prompt() {{\nprecmd_functions=( \"${{(@)precmd_functions:#__scnterm_ssh_first_prompt}}\" ); __scnterm_ssh_install\n}}\nprecmd_functions+=(__scnterm_ssh_first_prompt)", include_str!("zshenv.sh"));
    let script = format!(
        r#"umask_saved=$(umask)
umask 077
dir=$(mktemp -d /tmp/scnterm-zsh.XXXXXXXXXXXX) || {{ umask "$umask_saved"; exec "$@"; }}
trap 'rm -f "$dir/.zshenv"; rmdir "$dir"' EXIT
trap 'exit 1' HUP INT TERM
printf '%s\n' {} > "$dir/.zshenv" || {{ umask "$umask_saved"; "$@"; exit $?; }}
umask "$umask_saved"
SCNTERM_HAD_ZDOTDIR="${{ZDOTDIR+x}}" SCNTERM_OLD_ZDOTDIR="${{ZDOTDIR-}}" ZDOTDIR="$dir" "$@""#,
        shell_words::quote(&zshenv)
    );
    format!("sh -c {} scnterm {command}", shell_words::quote(&script))
}

pub fn posix_login(fallback: &str) -> String {
    let bash = launch("bash", r#""$SHELL" -l"#);
    let zsh = launch("zsh", r#""$SHELL" -l"#);
    format!(r#"case "$SHELL" in */bash) exec {bash} ;; */zsh) exec {zsh} ;; *) {fallback} ;; esac"#)
}

// SSH exec 的三个描述符都来自 socketpair。复制为标准库套接字供异步读写使用。
#[cfg(unix)]
fn socket(fd: filedescriptor::FileDescriptor) -> std::io::Result<std::os::unix::net::UnixStream> {
    use std::os::fd::AsFd;
    Ok(fd.as_fd().try_clone_to_owned()?.into())
}

#[cfg(windows)]
fn socket(fd: filedescriptor::FileDescriptor) -> std::io::Result<std::net::TcpStream> {
    use std::os::windows::io::AsSocket;
    Ok(fd.as_socket().try_clone_to_owned()?.into())
}

async fn exchange(session: &Session, command: &str, input: &[u8]) -> anyhow::Result<Vec<u8>> {
    smol::future::or(
        async {
            let exec = session.exec(command, None).await?;
            let mut stdin = smol::Async::new(socket(exec.stdin)?)?;
            stdin.write_all(input).await?;
            // SSH 层在 stdin 关闭时关闭整个通道，读取答复后再释放句柄。
            let mut output = Vec::new();
            smol::Async::new(socket(exec.stdout)?)?
                .take(1025)
                .read_to_end(&mut output)
                .await?;
            drop(stdin);
            ensure!(output.len() <= 1024, "SSH 通道返回的数据过长");
            Ok(output)
        },
        async {
            smol::Timer::after(Duration::from_secs(4)).await;
            anyhow::bail!("SSH 通道响应超时")
        },
    )
    .await
}

// 未指定启动程序时先在独立通道识别登录 Shell。探测失败保留 SSH 原生登录方式。
async fn login_command(session: &Session) -> Option<String> {
    let reply = exchange(session, r#"printf 'scnterm-shell:%s\n' "$SHELL""#, &[])
        .await
        .ok()?;
    let exe = std::str::from_utf8(&reply)
        .ok()?
        .trim_end_matches('\n')
        .strip_prefix("scnterm-shell:")?;
    if !exe.starts_with('/') || exe.chars().any(char::is_control) {
        return None;
    }
    Some(launch(
        shell_name(exe)?,
        &format!("{} -l", shell_words::quote(exe)),
    ))
}

pub fn valid_ticket(ticket: &str) -> bool {
    ticket.len() == 12 && ticket.bytes().all(|c| c.is_ascii_alphanumeric())
}

pub async fn deliver(session: &Session, ticket: &str, path: &str) -> anyhow::Result<()> {
    ensure!(valid_ticket(ticket), "SSH 目录请求标识无效");
    ensure!(
        path.starts_with('/') && path.len() <= 4096 && !path.chars().any(char::is_control),
        "SSH 目录路径无效"
    );
    // 路径走 stdin，不参与 Shell 解析。仅在编辑器刚创建的私有目录内发布完整请求。
    let writer = r#"test ! -L "$1" && test -O "$1" && cd "$1" && IFS= read -r line && (umask 077; set -C; printf '%s\n' "$line" > pending) && ln pending path && printf OK"#;
    let command = format!(
        "sh -c {} scnterm /tmp/scnterm-dir.{ticket}",
        shell_words::quote(writer)
    );
    let reply = exchange(session, &command, format!("{path}\n").as_bytes())
        .await
        .context("无法向远端 Shell 传递目录")?;
    ensure!(reply == b"OK", "远端 Shell 未接收目录，请重试");
    Ok(())
}

// 首次认证及同一连接上的新窗格都经此处，使用实际建立该 PTY 的会话。
pub async fn request_pty(
    session: &Session,
    term: &str,
    size: portable_pty::PtySize,
    command: Option<&str>,
    env: std::collections::HashMap<String, String>,
) -> anyhow::Result<(wezterm_ssh::SshPty, wezterm_ssh::SshChildProcess)> {
    if command.is_none() {
        if let Some(login) = login_command(session).await {
            // 部分服务器允许登录，但限制执行指定命令。此时仍可使用原生 SSH 登录。
            if let Ok(pty) = session
                .request_pty(term, size, Some(&login), Some(env.clone()))
                .await
            {
                return Ok(pty);
            }
        }
    }
    session.request_pty(term, size, command, Some(env)).await
}
