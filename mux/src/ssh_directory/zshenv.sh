# ScnTerm SSH Zsh 启动桥接：恢复原 ZDOTDIR，让其余登录文件使用原位置。
if [[ $SCNTERM_HAD_ZDOTDIR == x ]]; then
    export ZDOTDIR="$SCNTERM_OLD_ZDOTDIR"
else
    unset ZDOTDIR
fi
unset SCNTERM_HAD_ZDOTDIR SCNTERM_OLD_ZDOTDIR
if [[ -r ${ZDOTDIR-$HOME}/.zshenv ]]; then source "${ZDOTDIR-$HOME}/.zshenv"; fi
