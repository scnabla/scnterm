# ScnTerm 本地目录菜单。由交互式 Bash 或 Zsh 加载，路径只作为数据读取。
if [[ $- == *i* && -n ${SCNTERM_DIRECTORY_REQUEST-} ]]; then
    __scnterm_directory_var() {
        local encoded
        encoded=$(printf '%s' "$2" | command base64 | command tr -d '\r\n') || return
        printf '\033]1337;SetUserVar=%s=%s\007' "$1" "$encoded"
    }
    __scnterm_directory_action() {
        local token target result
        [[ -f "$SCNTERM_DIRECTORY_REQUEST" ]] || return 0
        {
            IFS= read -r token && IFS= read -r target
        } < "$SCNTERM_DIRECTORY_REQUEST" || return
        result=ok
        if [[ -n $target ]]; then
            builtin cd -- "$target" || result=error
        fi
        __scnterm_directory_var SCNTERM_LOCAL_DIRECTORY_REPLY "$token:$result:$PWD"
        if [[ -n ${ZSH_VERSION-} && -n $target ]]; then zle reset-prompt; fi
    }
    __scnterm_directory_bind() {
        local map
        if [[ -n ${BASH_VERSION-} ]]; then
            [[ -o emacs || -o vi ]] || return 1
            for map in emacs-standard vi-insert vi-command; do
                bind -m "$map" -x '"\C-x\C-g":__scnterm_directory_action' || return 1
            done
        elif [[ -n ${ZSH_VERSION-} && -o zle ]]; then
            zle -N __scnterm_directory_action || return 1
            for map in emacs viins vicmd; do
                bindkey -M "$map" '^X^G' __scnterm_directory_action || return 1
            done
        else
            return 1
        fi
        __scnterm_directory_pid=$$
        __scnterm_directory_var SCNTERM_LOCAL_DIRECTORY_PID "$$"
    }
    __scnterm_directory_bind
    unset -f __scnterm_directory_bind
fi
