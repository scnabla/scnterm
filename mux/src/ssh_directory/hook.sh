# ScnTerm SSH 常用目录：在当前 Shell 的行编辑器中处理请求，保留输入与光标。
__scnterm_ssh_var() {
    local data
    data=$(printf '%s' "$2" | command base64 | command tr -d '\r\n') || return
    printf '\033]1337;SetUserVar=%s=%s\007' "$1" "$data"
}

__scnterm_ssh_busy() {
    printf '\033]1337;SetUserVar=SCNTERM_SSH_DIRECTORY_READY=\007'
}

__scnterm_ssh_ready() {
    # 用户可在会话中关闭行编辑或改写提示符；失去执行前的清除标记时停止接受按键。
    if [[ -n ${BASH_VERSION-} ]]; then
        if [[ ( ! -o emacs && ! -o vi ) || ${PS0-} != *SCNTERM_SSH_DIRECTORY_READY=* ]]; then
            __scnterm_ssh_busy
            return
        fi
    elif [[ ! -o zle || ${preexec_functions[(Ie)__scnterm_ssh_busy]} == 0 ]]; then
        __scnterm_ssh_busy
        return
    fi
    printf '\033]1337;SetUserVar=SCNTERM_SSH_DIRECTORY_READY=MQ==\007'
}

__scnterm_ssh_pwd() {
    __scnterm_ssh_seq=$((__scnterm_ssh_seq + 1))
    __scnterm_ssh_var SCNTERM_SSH_DIRECTORY_PWD "$$-$__scnterm_ssh_seq:$PWD"
}

# 在子进程中等待独立 SSH 通道送来路径。超时、断开或正常返回时清理临时目录。
__scnterm_ssh_target() (
    local dir i target
    umask 077
    dir=$(command mktemp -d /tmp/scnterm-dir.XXXXXXXXXXXX) || return 1
    trap 'command rm -f -- "$dir/pending" "$dir/path"; command rmdir -- "$dir"' EXIT
    trap 'exit 1' HUP INT TERM
    __scnterm_ssh_var SCNTERM_SSH_DIRECTORY_WAIT "${dir##*.}" >/dev/tty || return 1
    for ((i=0; i<120; i++)); do
        if [[ -f $dir/path ]]; then
            IFS= read -r target < "$dir/path" && [[ $target == /* ]] || return 1
            printf '%s\n%s' "${dir##*.}" "$target"
            return
        fi
        command sleep 0.05 || return 1
    done
    return 1
)

__scnterm_ssh_cd() {
    local packet id target result
    packet=$(__scnterm_ssh_target) || return 1
    id=${packet%%$'\n'*}
    target=${packet#*$'\n'}
    result=ok
    builtin cd -- "$target" || result=error
    __scnterm_ssh_var SCNTERM_SSH_DIRECTORY_DONE "$id:$result:$PWD"
    if [[ -n ${ZSH_VERSION-} ]]; then zle reset-prompt; fi
}

__scnterm_ssh_install() {
    local map clear
    [[ $- == *i* ]] || return 1
    command -v base64 >/dev/null && command -v tr >/dev/null && command -v mktemp >/dev/null || return 1
    clear=$'\033]1337;SetUserVar=SCNTERM_SSH_DIRECTORY_READY=\007'
    if [[ -n ${BASH_VERSION-} ]]; then
        (( BASH_VERSINFO[0] > 4 || (BASH_VERSINFO[0] == 4 && BASH_VERSINFO[1] >= 4) )) || return 1
        [[ -o emacs || -o vi ]] || return 1
        for map in emacs-standard vi-insert vi-command; do
            bind -m "$map" -x '"\C-x\C-g":__scnterm_ssh_pwd' || return 1
            bind -m "$map" -x '"\C-x\C-]":__scnterm_ssh_cd' || return 1
        done
        PS0="$clear${PS0-}"
        PS2="\[${clear}\]${PS2-}"
        export -n PROMPT_COMMAND
    elif [[ -n ${ZSH_VERSION-} && -o zle ]]; then
        zle -N __scnterm_ssh_pwd && zle -N __scnterm_ssh_cd || return 1
        for map in emacs viins vicmd; do
            bindkey -M "$map" '^X^G' __scnterm_ssh_pwd || return 1
            bindkey -M "$map" '^X^]' __scnterm_ssh_cd || return 1
        done
        preexec_functions+=(__scnterm_ssh_busy)
        precmd_functions+=(__scnterm_ssh_ready)
        PS2="%{${clear}%}${PS2-}"
    else
        return 1
    fi
    __scnterm_ssh_seq=0
    __scnterm_ssh_installed=$$
    __scnterm_ssh_ready
}
