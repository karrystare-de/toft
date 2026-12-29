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
    local name
    COMPREPLY=()
    # toft reads the line itself and quotes each name for it: COMP_WORDS is cut at `:`, `=`
    # and `@`. Git Bash must not take the line for a path.
    while IFS= read -r name; do
        [[ -z $name ]] || COMPREPLY+=("$name")
    done < <(MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*' toft _complete --bash \\
        "${COMP_LINE:0:COMP_POINT}" "$COMP_WORDBREAKS" 2>/dev/null)
    # a value comes right after `since=`: no space (bash 3.2 has no compopt)
    [[ ${COMPREPLY[0]-} != *= ]] || compopt -o nospace 2>/dev/null || :
}
complete -o default -F _toft toft
""",
    "zsh": """\
# toft completion for zsh: add `eval "$(toft completion zsh)"` to ~/.zshrc (after compinit)
(( $+functions[compdef] )) || { autoload -U compinit && compinit; }
_toft() {
    local -a c typed
    typed=("${(@Q)words[2,CURRENT]}")  # without their quotes, which compadd writes itself
    typed[CURRENT-1]=${(Q)PREFIX}  # up to the cursor, and without a quote that is open
    c=("${(@f)$(toft _complete "${(@)typed}" 2>/dev/null)}")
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
    # each word without its quotes, as the program gets it
    $words = @(foreach ($word in $commandAst.CommandElements | Select-Object -Skip 1) {
        if ($word.StaticType -eq [string] -and $null -ne $word.Value) { $word.Value }
        else { $word.ToString() }
    })
    if ($wordToComplete -eq '') { $words += '' }
    # no two versions pass on a quote or an empty word alike: `--escaped` takes letters only
    $words = @(foreach ($word in $words) {
        if ($word -eq '') { '\\z' }
        else {
            [regex]::Replace($word, '[^A-Za-z0-9_-]', { '\\u{0:x4}' -f [int]$args[0].Value[0] })
        }
    })
    $console = [Console]::OutputEncoding
    try { [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false) } catch { }
    try { $names = @(toft _complete --escaped @words 2>$null) }
    finally { try { [Console]::OutputEncoding = $console } catch { } }
    # an older one drops the `"` in a word for a program, unless a `\\` stands before it, and
    # puts one after a word with spaces, where a last `\\` would take it away
    $drops = $PSVersionTable.PSVersion -lt [version]'7.3' -or
        "$PSNativeCommandArgumentPassing" -eq 'Legacy'
    foreach ($line in $names) {
        if (-not $line) { continue }
        $name, $of = $line -split "`t", 2  # what an id is of comes after a tab
        $shown = if ($of) { "$of ($name)" } else { $name }
        $typed = $name
        if ($typed -notmatch '^(--)?[A-Za-z0-9_][A-Za-z0-9_./:=-]*$') {
            if ($drops) { $typed = $typed -replace '(\\\\*)"', '$1$1\\"' }
            if ($drops -and $typed -match '\\s') { $typed = $typed -replace '(\\\\+)$', '$1$1' }
            # PowerShell ends a text at a curly quote too
            $typed = "'" + ($typed -replace "(['\\u2018-\\u201b])", '$1$1') + "'"
        }
        [System.Management.Automation.CompletionResult]::new(
            $typed, $shown, 'ParameterValue', $(if ($of) { $of } else { $name }))
    }
}
""",
}


def unix_lines(encoding: str | None = None) -> None:
    """Lines end in `\\n` alone, on Windows too: what a shell reads (Git Bash would keep a
    `\\r` in each completion, and in each line of a script it evaluates)."""
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(newline="\n", encoding=encoding)
