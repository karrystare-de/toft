"""The shell completion scripts `toft completion SHELL` prints: each calls the hidden
`toft _complete WORDS...` and offers the lines it prints."""

from __future__ import annotations

import io
import sys

SHELLS = ("bash", "zsh", "powershell")

SCRIPTS = {
    "bash": """\
# toft completion for bash: add `eval "$(toft completion bash)"` to ~/.bashrc
_toft() {
    # copy the words before changing IFS: bash 3.2 joins a quoted array slice with IFS
    local words=("${COMP_WORDS[@]:1:COMP_CWORD}")
    local IFS=$'\\n'
    COMPREPLY=($(toft _complete "${words[@]}" 2>/dev/null))
    # a value comes right after `since=`: no space (bash 3.2 has no compopt)
    [[ ${COMPREPLY[0]} != *= ]] || compopt -o nospace 2>/dev/null || :
}
complete -o default -F _toft toft
""",
    "zsh": """\
# toft completion for zsh: add `eval "$(toft completion zsh)"` to ~/.zshrc (after compinit)
(( $+functions[compdef] )) || { autoload -U compinit && compinit; }
_toft() {
    local -a c
    c=("${(@f)$(toft _complete "${(@)words[2,CURRENT]}" 2>/dev/null)}")
    c=(${c:#})  # no line is no name
    # none (an outside path): the shell completes a path, as bash's -o default does
    # a value comes right after `since=`: no space
    [[ ${c[1]} == *= ]] && compadd -S '' -a c && return
    (( ${#c} )) && compadd -a c || _files
}
compdef _toft toft
""",
    "powershell": """\
# toft completion for PowerShell: add this line to your $PROFILE:
#   toft completion powershell | Out-String | Invoke-Expression
Register-ArgumentCompleter -Native -CommandName toft -ScriptBlock {
    param($wordToComplete, $commandAst, $cursorPosition)
    $words = @($commandAst.CommandElements | Select-Object -Skip 1 |
        ForEach-Object { $_.ToString() })
    if ($wordToComplete -eq '') { $words += '""' }
    toft _complete @words 2>$null | ForEach-Object {
        [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_)
    }
}
""",
}


def unix_lines() -> None:
    """Lines end in `\\n` alone, on Windows too: what a shell reads (Git Bash would keep a
    `\\r` in each completion, and in each line of a script it evaluates)."""
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(newline="\n")
