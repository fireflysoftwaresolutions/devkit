# devkit shell integration — sourced from ~/.zshrc (managed by `dev install`).
# Copyright (c) 2026 Firefly Software Solutions Inc.
# SPDX-License-Identifier: Apache-2.0

export DEVKIT_HOME="${${(%):-%x}:A:h:h}"
typeset -U path
path=("$HOME/.local/bin" $path)

# Docker runs on Colima; SDKs (Testcontainers, docker-java, docker-py) read DOCKER_HOST, not docker contexts.
export DOCKER_HOST="unix://$HOME/.colima/default/docker.sock"
export TESTCONTAINERS_DOCKER_SOCKET_OVERRIDE=/var/run/docker.sock

# Java: Homebrew's openjdk is keg-only; expose it (and JAVA_HOME) unless a JDK is already registered with macOS.
# Homebrew lives in /opt/homebrew on Apple Silicon and /usr/local on Intel Macs.
_dk_brew="${HOMEBREW_PREFIX:-/opt/homebrew}"
[[ -x "$_dk_brew/bin/brew" ]] || _dk_brew=/usr/local
if ! /usr/libexec/java_home >/dev/null 2>&1 && [[ -d "$_dk_brew/opt/openjdk" ]]; then
  export JAVA_HOME="$_dk_brew/opt/openjdk/libexec/openjdk.jdk/Contents/Home"
  path=("$_dk_brew/opt/openjdk/bin" $path)
elif [[ -z "$JAVA_HOME" ]]; then
  export JAVA_HOME="$(/usr/libexec/java_home 2>/dev/null)"
fi

# Keep tools quiet and private.
export NG_CLI_ANALYTICS=false
export NEXT_TELEMETRY_DISABLED=1
export SUPERPOWERS_DISABLE_TELEMETRY=1
# Security tools run by people and agents: no telemetry, no update checks.
export TRIVY_DISABLE_TELEMETRY=true TRIVY_SKIP_VERSION_CHECK=true SEMGREP_SEND_METRICS=off
export SYFT_CHECK_FOR_APP_UPDATE=false GRYPE_CHECK_FOR_APP_UPDATE=false CLAUDE_SECURITY_SCAN_TIP=off
# The CLIs people and agents run: the cross-vendor DO_NOT_TRACK, the GitHub CLI's command events, Homebrew, the Azure
# CLI, and the Google Cloud CLI send no usage data. Claude Code's own telemetry is the developer's choice: no
# DISABLE_TELEMETRY here (docs/configuration.md, Data that leaves your Mac).
export DO_NOT_TRACK=1 GH_TELEMETRY=0 HOMEBREW_NO_ANALYTICS=1
export AZURE_CORE_COLLECT_TELEMETRY=false CLOUDSDK_CORE_DISABLE_USAGE_REPORTING=true

# The zsh helpers that change how the shell behaves (fzf pickers and their keys) are on once the developer said yes
# to `dev setup shell`, which writes this file (lib/devkit/completion.py, helpers_file).
typeset -g _dk_helpers=
[[ -r $HOME/.local/state/devkit/shell/helpers ]] && IFS= read -r _dk_helpers < $HOME/.local/state/devkit/shell/helpers

# dcd <project> [branch]: cd into a project by its alias, id or part of its name, or into its managed worktree for
# branch (several matches: dev lists them). With the zsh helpers on, `dcd` alone picks a project or worktree with fzf.
dcd() {
  local p
  if (( ! $# )) && (( $+functions[_devkit_pick] )); then
    p="$(_devkit_pick places 'go to' --with-nth=2,1)" && [[ -n $p ]] || return
  else
    p="$(dev go "$@")" || return
  fi
  cd "$p" || return
}

# dwt <branch> [--base REF]: create (or reuse) a managed worktree and cd into it.
dwt() {
  local p
  p="$(dev wt new "$@")" || return
  cd "$p" || return
}

# Completion: shell/completions/_dev is generated from dev's own parser (`dev completion zsh`); dcd and dwt borrow
# its live values (projects, worktrees, branches), loading it first when no `dev` Tab has yet.
fpath=("$DEVKIT_HOME/shell/completions" $fpath)
(( $+functions[compdef] )) || { autoload -Uz compinit && compinit -C }
autoload -Uz _dev && compdef _dev dev
_dcd() {
  (( $+functions[_dev_live] )) || source "$DEVKIT_HOME/shell/completions/_dev"
  local -a _dev_words
  _dev_words=("${words[@]}")
  _arguments ':project: _dev_live projects -' ':worktree: _dev_live worktrees @1'
}
_dwt() {
  (( $+functions[_dev__wt__new] )) || source "$DEVKIT_HOME/shell/completions/_dev"
  local -a _dev_words
  _dev_words=("${words[@]}")
  _dev__wt__new
}
compdef _dcd dcd
compdef _dwt dwt

# The fzf pickers, with the zsh helpers on and fzf installed: Ctrl-X i inserts a work item's id, Ctrl-X p a project
# and Ctrl-X b a branch (compinit already takes Ctrl-X t; keys you bound yourself keep your binding); `dpick <kind>`
# prints one; `dcd` alone picks a place.
if [[ $_dk_helpers == on ]] && (( $+commands[fzf] )); then
  # _devkit_pick KIND PROMPT [FZF OPTION…]: pick one of devkit's live values of KIND with fzf; prints the value.
  _devkit_pick() {
    local kind=$1 prompt=$2 sel
    shift 2
    sel=$(command dev __complete $kind --tab 2>/dev/null \
      | fzf --height=40% --reverse --select-1 --exit-0 --delimiter=$'\t' --prompt="$prompt> " "$@") || return
    print -r -- "${sel%%$'\t'*}"
  }

  # dpick [task|project|branch|worktree|step|plan|member]: print one, picked with fzf: git switch "$(dpick branch)".
  dpick() {
    local -A kinds=(task tasks project projects branch branches worktree worktrees step steps plan plans
                    member crew)
    local k=${kinds[${1:-task}]}
    if [[ -z $k ]]; then
      print -u2 "dpick: one of ${(j:, :)${(ko)kinds}}"
      return 2
    fi
    _devkit_pick $k ${1:-task}
  }

  _devkit_insert() {
    local v
    v=$(_devkit_pick "$@" </dev/tty)
    zle reset-prompt
    [[ -n $v ]] && LBUFFER+="${(q)v} "
  }
  devkit-pick-task() { _devkit_insert tasks task }
  devkit-pick-project() { _devkit_insert projects project }
  devkit-pick-branch() { _devkit_insert branches branch }
  zle -N devkit-pick-task
  zle -N devkit-pick-project
  zle -N devkit-pick-branch
  () {
    local km key bound
    local -A widget=(i devkit-pick-task p devkit-pick-project b devkit-pick-branch)
    for km in emacs viins; do
      bound=$(bindkey -M $km)
      for key in i p b; do
        [[ $bound == *\"^X$key\"* ]] || bindkey -M $km "^X$key" $widget[$key]
      done
    done
  }
fi

# The devkit segment in the prompt (spec P-fxs316lh3nw R9), on once `dev setup prompt` recorded how it reaches the
# prompt (the mode file below). Each prompt, _devkit_prompt reads the cache that devkit's hooks and commands write
# (lib/devkit/prompt.py, whose segment() has the same rule) with zsh builtins only: no Python, git or other program
# runs, so a prompt costs well under 5 ms. It exports DEVKIT_PROMPT and DEVKIT_PROMPT_ASK (plain text, for Starship,
# oh-my-posh and Powerlevel10k) and sets _dk_prompt_zsh (colored and %-escaped, for devkit's own zsh block).
# Outside devkit projects they are unset or empty.
typeset -g _dk_pdir="$HOME/.local/state/devkit/prompt" _dk_pmode= _dk_psig= _dk_prompt_zsh=
[[ -r $_dk_pdir/mode ]] && IFS= read -r _dk_pmode < $_dk_pdir/mode
if [[ -n $_dk_pmode && $_dk_pmode != off ]] && zmodload -F zsh/stat b:zstat 2>/dev/null \
    && zmodload zsh/datetime 2>/dev/null; then
  typeset -gA _dkp_alias _dkp_ts _dkp_crew _dkp_ask _dkp_ck _dkp_head _dkp_ref

  _devkit_prompt() {
    emulate -L zsh
    setopt extended_glob
    local f=$_dk_pdir/cache.zsh d a ck g c h t ts seg ask zs star run ok bad dots sep
    local -i n=0 q=0 wide=0 now=$EPOCHSECONDS
    local -A st dst
    # The cache is sourced, so it is read only when it is a regular file (not a symlink) of this user's that no one
    # else can write, in a folder of this user's that no one else can write; and again only when it changed (devkit
    # replaces it, so its inode changes).
    if ! zstat -L -H st -- $f 2>/dev/null || ! zstat -L -H dst -- $_dk_pdir 2>/dev/null \
        || (( st[uid] != UID || dst[uid] != UID || (st[mode] & 8#170000) != 8#100000 \
              || (dst[mode] & 8#170000) != 8#040000 || (st[mode] | dst[mode]) & 8#022 )); then
      _dk_psig= _dk_prompt_zsh=
      unset DEVKIT_PROMPT DEVKIT_PROMPT_ASK
      return 0
    fi
    if [[ "${st[inode]}:${st[mtime]}:${st[size]}" != $_dk_psig ]]; then
      _dkp_alias=() _dkp_ts=() _dkp_crew=() _dkp_ask=() _dkp_ck=() _dkp_head=() _dkp_ref=()
      source $f
      _dk_psig="${st[inode]}:${st[mtime]}:${st[size]}"
    fi
    # The nearest devkit checkout at or above this folder.
    d=${PWD:A}
    while [[ -n $d ]] && (( ! ${+_dkp_alias[$d]} )); do d=${d%/*}; done
    if [[ -z $d ]]; then
      _dk_prompt_zsh=
      unset DEVKIT_PROMPT DEVKIT_PROMPT_ASK
      return 0
    fi
    if [[ ${LC_ALL:-${LC_CTYPE:-$LANG}} == (#i)*utf(-|)8* ]]; then
      star='✦' run='▸' ok='✓' bad='✗' dots='…' sep='·'
    else
      star='*' run='>' ok='ok' bad='x' dots='...' sep='-'
    fi
    (( ${COLUMNS:-80} >= 100 )) && wide=1
    a=${_dkp_alias[$d]}
    (( ${#a} > 16 )) && a="${a[1,16]}$dots"
    seg="$star $a" zs="%F{215}$star%f %B${a//\%/%%}%b"
    # Only digits reach arithmetic: there, an array subscript in a value (path[$(cmd)]) would run a command.
    ts=${_dkp_ts[$d]}
    [[ $ts == <-> ]] || ts=0
    if (( now - ts < 86400 )); then
      # Members whose heartbeat is newer than 15 minutes in a run still working: devkit wrote when each stops.
      for t in ${=_dkp_crew[$d]}; do [[ $t == <-> ]] && (( t > now )) && (( n++ )); done
      if (( n )); then
        if (( wide )); then seg+=" $sep $n working" zs+=" $sep %F{cyan}$n working%f"
        else seg+=" $run$n" zs+=" %F{cyan}$run$n%f"; fi
      fi
      # Checks belong to the branch they were recorded for: hidden once HEAD is elsewhere.
      ck=${_dkp_ck[$d]}
      if [[ -n $ck && -n ${_dkp_head[$d]} ]]; then
        h=
        { IFS= read -r h < ${_dkp_head[$d]} } 2>/dev/null
        [[ $h == "${_dkp_ref[$d]}" ]] || ck=
      fi
      case $ck in
        passed) g=$ok c=green ;;
        failed) g=$bad c=red ;;
        running) g=$dots c=yellow ;;
        *) g= ;;
      esac
      if [[ -n $g ]]; then
        if (( wide )); then seg+=" $sep checks $g" zs+=" $sep checks %F{$c}$g%f"
        else seg+=" $g" zs+=" %F{$c}$g%f"; fi
      fi
      [[ ${_dkp_ask[$d]} == <-> ]] && q=${_dkp_ask[$d]}
      if (( q > 0 )); then
        if (( wide )); then ask="! $q question"; (( q > 1 )) && ask+=s; ask+=" for you"; else ask="!$q"; fi
      fi
    fi
    export DEVKIT_PROMPT=$seg
    if [[ -n $ask ]]; then export DEVKIT_PROMPT_ASK=$ask; else unset DEVKIT_PROMPT_ASK; fi
    if [[ -n $NO_COLOR ]]; then
      _dk_prompt_zsh="${seg//\%/%%} ${ask:+$ask }"
    else
      _dk_prompt_zsh="$zs ${ask:+%K{red}%F{white}%B $ask %b%f%k }"
    fi
  }
  # First of the precmd functions: oh-my-posh and Powerlevel10k draw the prompt in theirs, so the text is set before.
  precmd_functions=(_devkit_prompt ${precmd_functions:#_devkit_prompt})
  autoload -Uz add-zsh-hook

  # devkit's own zsh block, for a prompt without Starship, oh-my-posh or Powerlevel10k: the segment goes first in
  # PROMPT (and back again when a theme sets PROMPT anew), and ~/.zshrc stays as it is.
  if [[ $_dk_pmode == zsh ]]; then
    setopt prompt_subst
    _devkit_prompt_prefix() {
      [[ $PROMPT == *'${_dk_prompt_zsh}'* ]] || PROMPT='${_dk_prompt_zsh}'$PROMPT
    }
    add-zsh-hook precmd _devkit_prompt_prefix
  fi
fi
