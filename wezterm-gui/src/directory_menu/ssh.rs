//! ScnTerm SSH 目录菜单：核对编辑状态、唤起 Shell 按键并匹配本次操作的答复。
use super::{check_pane, storage::validate_path};
use anyhow::{bail, ensure, Context};
use mux::pane::Pane;
use mux::ssh::RemoteSshDomain;
use mux::ssh_directory;
use mux::termwiztermtab::TermWizTerminal;
use std::time::{Duration, Instant};
use termwiz::input::{InputEvent, KeyCode, KeyEvent};
use termwiz::terminal::Terminal;

const READY: &str = "SCNTERM_SSH_DIRECTORY_READY";
const PWD: &str = "SCNTERM_SSH_DIRECTORY_PWD";
const WAIT: &str = "SCNTERM_SSH_DIRECTORY_WAIT";
const DONE: &str = "SCNTERM_SSH_DIRECTORY_DONE";

fn wait_for<T>(
    pane: &dyn Pane,
    var: &str,
    mut cancel: Option<&mut TermWizTerminal>,
    mut accept: impl FnMut(&str) -> Option<T>,
) -> anyhow::Result<Option<T>> {
    let deadline = Instant::now() + Duration::from_secs(5);
    loop {
        check_pane(pane)?;
        let vars = pane.copy_user_vars();
        ensure!(
            vars.get(READY).is_some_and(|v| v == "1"),
            "请先回到已启用常用目录的远端 Shell 提示符"
        );
        if let Some(term) = cancel.as_deref_mut() {
            if matches!(
                term.poll_input(Some(Duration::ZERO))?,
                Some(InputEvent::Key(KeyEvent {
                    key: KeyCode::Escape,
                    ..
                }))
            ) {
                return Ok(None);
            }
        }
        if let Some(value) = vars.get(var).and_then(|s| accept(s)) {
            return Ok(Some(value));
        }
        if Instant::now() >= deadline {
            bail!("远端 Shell 未响应目录操作，请回到提示符后重试");
        }
        std::thread::sleep(Duration::from_millis(25));
    }
}

pub fn request(
    pane: &dyn Pane,
    ssh: &RemoteSshDomain,
    term: &mut TermWizTerminal,
    target: Option<&str>,
) -> anyhow::Result<Option<String>> {
    check_pane(pane)?;
    let vars = pane.copy_user_vars();
    ensure!(
        vars.get(READY).is_some_and(|v| v == "1"),
        "当前 SSH 会话未就绪，请回到已适配的 Bash 或 Zsh 提示符"
    );
    let path = if let Some(target) = target {
        validate_path(target)?;
        let session = ssh.directory_session().context("SSH 连接已关闭")?;
        pane.writer().write_all(b"\x18\x1d")?;
        let ticket = wait_for(pane, WAIT, None, |s| {
            (Some(s) != vars.get(WAIT).map(String::as_str) && ssh_directory::valid_ticket(s))
                .then(|| s.to_owned())
        })?
        .context("远端 Shell 未接收目录切换请求")?;
        smol::block_on(ssh_directory::deliver(&session, &ticket, target))?;
        let prefix = format!("{ticket}:");
        let result = wait_for(pane, DONE, None, |s| {
            s.strip_prefix(&prefix).map(str::to_owned)
        })?
        .context("远端 Shell 未确认目录切换")?;
        result
            .strip_prefix("ok:")
            .context("远端 Shell 无法进入所选目录")?
            .to_owned()
    } else {
        pane.writer().write_all(b"\x18\x07")?;
        let Some(path) = wait_for(pane, PWD, Some(term), |s| {
            if Some(s) == vars.get(PWD).map(String::as_str) {
                return None;
            }
            Some(s.split_once(':')?.1.to_owned())
        })?
        else {
            return Ok(None);
        };
        path
    };
    validate_path(&path)?;
    Ok(Some(path))
}
