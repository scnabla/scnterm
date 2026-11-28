//! ScnTerm 扩展：本地与 SSH 常用目录菜单，在覆盖层线程中读取路径、保存列表及处理按键。

mod local;
mod ssh;
mod storage;

use anyhow::{ensure, Context};
use mux::domain::Domain;
use mux::pane::Pane;
use mux::ssh::RemoteSshDomain;
use mux::termwiztermtab::TermWizTerminal;
use std::sync::Arc;
use storage::{connection_key, Store};
use termwiz::cell::{AttributeChange, Intensity};
use termwiz::color::ColorAttribute;
use termwiz::input::{InputEvent, KeyCode, KeyEvent, Modifiers};
use termwiz::surface::{Change, CursorVisibility, Position};
use termwiz::terminal::Terminal;

fn readable(text: &str) -> String {
    text.chars()
        .map(|c| if c.is_control() { ' ' } else { c })
        .collect()
}

fn render(
    term: &mut TermWizTerminal,
    title: &str,
    paths: &[String],
    selected: usize,
    notice: &str,
) -> anyhow::Result<()> {
    let size = term.get_screen_size()?;
    let width = size.cols.saturating_sub(2);
    let count = size.rows.saturating_sub(6).max(1);
    let first = selected.saturating_sub(count - 1);
    let orange = ColorAttribute::TrueColorWithDefaultFallback((255, 181, 46).into());
    let mut changes = vec![
        Change::ClearScreen(ColorAttribute::Default),
        Change::CursorPosition {
            x: Position::Absolute(0),
            y: Position::Absolute(0),
        },
        Change::CursorVisibility(CursorVisibility::Hidden),
    ];
    for text in [title, "↑↓ 选择  Enter 进入/添加  - 删除记录  Esc 关闭", ""] {
        changes.push(Change::Text(format!(
            "{}\r\n",
            termwiz_funcs::truncate_right(&readable(text), width)
        )));
    }
    for index in first..=(paths.len().min(first + count - 1)) {
        let chosen = index == selected;
        changes.push(
            AttributeChange::Foreground(if chosen {
                orange
            } else {
                ColorAttribute::Default
            })
            .into(),
        );
        changes.push(
            AttributeChange::Intensity(if chosen {
                Intensity::Bold
            } else {
                Intensity::Normal
            })
            .into(),
        );
        let label = if index == 0 {
            "添加当前目录"
        } else {
            &paths[index - 1]
        };
        let line = format!("{} {}", if chosen { "▶" } else { " " }, label);
        changes.push(Change::Text(format!(
            "{}\r\n",
            termwiz_funcs::truncate_right(&line, width)
        )));
    }
    changes.push(AttributeChange::Foreground(ColorAttribute::Default).into());
    changes.push(AttributeChange::Intensity(Intensity::Normal).into());
    changes.push(Change::Text(format!(
        "\r\n{}\r\n",
        termwiz_funcs::truncate_right(&readable(notice), width)
    )));
    term.render(&changes)?;
    term.flush()?;
    Ok(())
}

fn wait_close(term: &mut TermWizTerminal, message: &str) -> anyhow::Result<()> {
    loop {
        let width = term.get_screen_size()?.cols.saturating_sub(2);
        term.render(&[
            Change::ClearScreen(ColorAttribute::Default),
            Change::CursorPosition {
                x: Position::Absolute(0),
                y: Position::Absolute(0),
            },
            Change::CursorVisibility(CursorVisibility::Hidden),
            Change::Text(format!(
                "常用目录\r\n\r\n{}\r\n\r\nEnter / Esc 关闭",
                termwiz_funcs::truncate_right(&readable(message), width)
            )),
        ])?;
        term.flush()?;
        match term.poll_input(None)? {
            None
            | Some(InputEvent::Key(KeyEvent {
                key: KeyCode::Escape | KeyCode::Enter,
                ..
            })) => return Ok(()),
            _ => {}
        }
    }
}

fn check_pane(pane: &dyn Pane) -> anyhow::Result<()> {
    ensure!(!pane.is_dead(), "终端会话已关闭");
    ensure!(
        !pane.is_alt_screen_active(),
        "请先退出当前全屏程序，回到命令提示符"
    );
    Ok(())
}

pub fn run(
    mut term: TermWizTerminal,
    pane: Arc<dyn Pane>,
    domain: Option<Arc<dyn Domain>>,
    bookmarks_file: std::path::PathBuf,
) -> anyhow::Result<()> {
    term.set_raw_mode()?;
    term.render(&[Change::Title("常用目录".into())])?;
    let setup = (|| -> anyhow::Result<(String, Store, bool)> {
        let domain = domain
            .as_ref()
            .context("请在本地终端或内置 SSH 连接中打开目录菜单")?;
        if domain.downcast_ref::<mux::domain::LocalDomain>().is_some()
            && domain.domain_name() == "local"
            && pane.serial_log().is_none()
        {
            return Ok((
                "常用目录 · 本地".into(),
                Store::new(bookmarks_file, storage::LOCAL_KEY.into()),
                true,
            ));
        }
        let ssh = domain
            .downcast_ref::<RemoteSshDomain>()
            .context("请在本地终端或内置 SSH 连接中打开目录菜单")?;
        let options = ssh.ssh_config().context("无法读取当前 SSH 连接配置")?;
        let host = options.get("hostname").context("SSH 连接缺少主机名")?;
        let user = options.get("user").context("SSH 连接缺少用户名")?;
        let port = options.get("port").map(String::as_str).unwrap_or("22");
        let key = connection_key(domain.domain_name(), host, port, user)?;
        let store = Store::new(bookmarks_file, key);
        Ok((
            format!("常用目录 · {}", readable(domain.domain_name())),
            store,
            false,
        ))
    })();
    let (title, store, is_local) = match setup {
        Ok(result) => result,
        Err(err) => return wait_close(&mut term, &format!("{err:#}")),
    };
    let mut paths = match store.list() {
        Ok(paths) => paths,
        Err(err) => return wait_close(&mut term, &format!("{err:#}")),
    };
    let mut selected = if paths.is_empty() { 0 } else { 1 };
    let request = |term: &mut TermWizTerminal, target: Option<&str>| {
        if is_local {
            local::request(&*pane, target).map(Some)
        } else {
            let ssh = domain
                .as_ref()
                .and_then(|domain| domain.downcast_ref::<RemoteSshDomain>())
                .context("SSH 连接已关闭")?;
            ssh::request(&*pane, ssh, term, target)
        }
    };
    let mut notice = String::new();
    loop {
        render(&mut term, &title, &paths, selected, &notice)?;
        let event = match term.poll_input(None)? {
            Some(event) => event,
            None => return Ok(()),
        };
        match event {
            InputEvent::Key(KeyEvent {
                key: KeyCode::Escape,
                ..
            }) => return Ok(()),
            InputEvent::Key(KeyEvent {
                key: KeyCode::Char('c' | 'C'),
                modifiers: Modifiers::CTRL,
            }) => return Ok(()),
            InputEvent::Key(KeyEvent {
                key: KeyCode::UpArrow,
                ..
            }) => selected = selected.saturating_sub(1),
            InputEvent::Key(KeyEvent {
                key: KeyCode::DownArrow,
                ..
            }) => selected = (selected + 1).min(paths.len()),
            InputEvent::Key(KeyEvent {
                key: KeyCode::Char('-'),
                modifiers: Modifiers::NONE,
            }) => {
                if selected == 0 {
                    notice = "请选择要删除的目录记录".into();
                    continue;
                }
                match store.update(&paths[selected - 1], false) {
                    Ok(updated) => {
                        paths = updated;
                        selected = selected.min(paths.len());
                        notice = "已删除目录记录".into();
                    }
                    Err(err) => notice = format!("{err:#}"),
                }
            }
            InputEvent::Key(KeyEvent {
                key: KeyCode::Enter,
                ..
            }) if selected == 0 => {
                render(
                    &mut term,
                    &title,
                    &paths,
                    selected,
                    if is_local {
                        "正在读取当前目录"
                    } else {
                        "正在读取当前目录，Esc 关闭"
                    },
                )?;
                match request(&mut term, None) {
                    Ok(None) => return Ok(()),
                    Ok(Some(path)) => match store.update(&path, true) {
                        Ok(updated) => {
                            let existed = paths.contains(&path);
                            paths = updated;
                            selected = paths.iter().position(|p| p == &path).map_or(0, |i| i + 1);
                            notice = if existed {
                                "该目录已在列表中"
                            } else {
                                "已添加当前目录"
                            }
                            .into();
                        }
                        Err(err) => notice = format!("{err:#}"),
                    },
                    Err(err) => notice = format!("{err:#}"),
                }
            }
            InputEvent::Key(KeyEvent {
                key: KeyCode::Enter,
                ..
            }) => match request(&mut term, Some(&paths[selected - 1])) {
                Ok(_) => return Ok(()),
                Err(err) => notice = format!("{err:#}"),
            },
            _ => {}
        }
    }
}
