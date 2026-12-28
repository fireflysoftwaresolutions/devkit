# bash completion for devkit's `dev` command. Generated from dev's own parser (lib/devkit/cli.py, build_parser) by
# `dev completion bash`: do not edit it by hand. Load it from your bash startup file with:
#   eval "$(dev completion bash)"
# After changing a command, run: bin/dev completion bash > shell/completions/dev.bash
# CI fails while this file differs from the parser (selfcheck D13).

# _dev_values KIND [ARG]: _dev_reply = the values of `dev __complete KIND [ARG]` (descriptions dropped) for the project
# or initiative the line names (-p, -i), kept for $_dev_ttl seconds (10). A Tab that has older values to offer waits at
# most $_dev_wait seconds (0.1) for the command, and the first of its kind in this shell $_dev_first_wait (0.5); bash
# 3.2 waits whole seconds, so 1 s. Past it, the last values are offered and the command finishes in the background for
# a later Tab. A fetch whose file is still missing after $_dev_stale seconds (30) died: the next Tab starts another.
_dev_values() {
  local kind=$1 arg=$2 key var at= f= since= line w ok= wait=${_dev_wait:-0.1} i c h rest
  local dir=${XDG_CACHE_HOME:-$HOME/.cache}/devkit/complete
  local -a cmd vals
  _dev_reply=()
  cmd=(dev __complete "$kind")
  for (( i = 1; i < COMP_CWORD; i++ )); do
    case ${COMP_WORDS[i]} in
      -p|--project|-i|--initiative)
        w=${COMP_WORDS[i+1]}
        [[ $w == = ]] && w=${COMP_WORDS[i+2]}
        case ${COMP_WORDS[i]} in
          -p|--project) cmd+=(--project "$w") ;;
          *) cmd+=(--initiative "$w") ;;
        esac ;;
    esac
  done
  [[ -n $arg && $arg != - ]] && cmd+=("$arg")
  key="${cmd[*]:2}"
  case " $_dev_here " in
    *" $kind "*) key="$key @$PWD" ;;
  esac
  # One variable per key: its name is the key with each character that is not an ASCII letter or digit written as
  # _<hex>_, so the folders a-b and a_b get two names. The letters are spelled out: under a UTF-8 locale, bash 3.2's
  # [a-zA-Z] also matches letters such as ñ, which no variable name may hold, so a folder named diseño would break
  # every Tab (and eval would run a word of its path).
  var=_dev_c_ rest=$key
  while [[ -n $rest ]]; do
    c=${rest:0:1} rest=${rest:1}
    if [[ $c == [abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789] ]]; then
      var+=$c
    else
      printf -v h '_%x_' "'$c"
      var+=$h
    fi
  done
  eval "at=\${${var}_at:-}; f=\${${var}_pending:-}; since=\${${var}_since:-0}"
  if [[ -n $at ]] && (( SECONDS - at < ${_dev_ttl:-10} )); then
    eval "_dev_reply=(\"\${${var}[@]}\")"
    return 0
  fi
  if [[ -n $f && ! -e $f ]] && (( SECONDS - since >= ${_dev_stale:-30} )); then
    rm -f "$f.part"
    f=
  fi
  if [[ -z $f ]]; then
    [[ -d $dir ]] || mkdir -p -m 700 "$dir" 2>/dev/null || return 1
    if [[ -z $_dev_swept ]]; then
      _dev_swept=1
      find "$dir" -maxdepth 1 -type f -mmin +1440 -delete 2>/dev/null
    fi
    f=$dir/$$.$RANDOM$RANDOM
    [[ -n $at ]] || wait=${_dev_first_wait:-0.5}
    if (( BASH_VERSINFO[0] < 4 )); then
      wait=${wait%%.*}
      (( ${wait:-0} < 1 )) && wait=1
    fi
    exec 9< <("${cmd[@]}" >"$f.part" 2>/dev/null; mv -f "$f.part" "$f" 2>/dev/null; echo)
    IFS= read -r -t "$wait" -u 9 line && ok=1
    exec 9<&-
    [[ -n $ok ]] || eval "${var}_pending=\$f; ${var}_since=\$SECONDS"
  fi
  if [[ -e $f ]]; then
    vals=()
    while IFS= read -r line; do
      line=${line//\\:/$'\001'}
      line=${line%%:*}
      [[ -n $line ]] && vals+=("${line//$'\001'/:}")
    done < "$f"
    rm -f "$f"
    eval "${var}_pending=; ${var}_at=\$SECONDS; ${var}=(\"\${vals[@]}\")"
  fi
  eval "_dev_reply=(\"\${${var}[@]}\")"
  return 0
}

# No word below is split by an unquoted expansion, which would also expand it as a file pattern: `*f` (any number of
# files) would match main.tf. Specs are split by pattern matching, compgen's output one line at a time, and no shell
# option changes, so a Ctrl-C during a Tab leaves the shell as it was.

# _dev_add ARGS…: add the words `compgen ARGS…` prints to COMPREPLY, one per line, as they are.
_dev_add() {
  local x
  while IFS= read -r x; do
    COMPREPLY+=("$x")
  done < <(compgen "$@")
}

# _dev_q VALUE: q (the caller's) = VALUE escaped as the shell reads it back, with a leading ~ left bare: bash 5's %q
# writes ~/Documents as \~/Documents, which names a folder called ~ in the current one instead of your home folder's.
_dev_q() {
  printf -v q '%q' "$1"
  [[ $q == '\~'* ]] && q=${q#\\}
  return 0
}

# _dev_unq WORD: u (the caller's) = WORD as the shell reads it, without its backslashes and quotes: `my\ fi` and
# 'my fi' are the folder's `my fi`, which compgen and the values are matched against.
_dev_unq() {
  local s=$1 c open=
  u=
  while [[ -n $s ]]; do
    c=${s:0:1} s=${s:1}
    if [[ $open == "'" ]]; then
      [[ $c == "'" ]] && open= || u+=$c
    elif [[ $c == '\' ]]; then
      u+=${s:0:1} s=${s:1}
    elif [[ -z $open && ( $c == "'" || $c == '"' ) ]]; then
      open=$c
    elif [[ $c == '"' ]]; then
      open=
    else
      u+=$c
    fi
  done
  return 0
}

# _dev_files -f|-d: add the files (-f) or folders (-d) that start with the word being typed to COMPREPLY, each escaped
# as the shell reads it back: x\[1\].txt, not a pattern that names x1.txt when the line runs.
_dev_files() {
  local x q
  while IFS= read -r x; do
    _dev_q "$x"
    COMPREPLY+=("$q")
  done < <(compgen "$1" -- "$_dev_cur")
}

# _dev_complete_with TOKEN: COMPREPLY = what TOKEN (from _dev_spec) offers for the word being typed: c:<words>
# (choices), m:<words> (a comma list), f (files), d (folders), l:<kinds>:<arg>:<words>:<f|d> (live values), n.
# compgen splits a word list on IFS: the default, set as a local so a value the user gave IFS cannot change the split.
_dev_complete_with() {
  local t=$1 cur=$_dev_cur kinds arg words files k v q w pre IFS=$' \t\n'  # nosemgrep: bash.lang.security.ifs-tampering.ifs-tampering (local)
  case $t in
    c:*) w=${t#c:}
         _dev_add -W "${w//,/ }" -- "$cur" ;;
    m:*) w=${t#m:}
         pre=
         [[ $cur == *,* ]] && pre=${cur%,*},
         _dev_add -P "$pre" -W "${w//,/ }" -- "${cur##*,}" ;;
    f|d) _dev_files "-$t" ;;
    l:*) IFS=: read -r _ kinds arg words files <<< "$t"
         IFS=$' \t\n'  # nosemgrep: bash.lang.security.ifs-tampering.ifs-tampering (the local, back to the default)
         [[ $arg == @* ]] && arg=${_dev_args[${arg#@} - 1]:--}
         _dev_add -W "${words//,/ }" -- "$cur"
         kinds=$kinds,
         while [[ -n $kinds ]]; do
           k=${kinds%%,*}
           kinds=${kinds#*,}
           [[ -z $k || $k == - ]] && continue
           _dev_values "$k" "$arg"
           for v in "${_dev_reply[@]}"; do
             [[ $v == "$cur"* ]] || continue
             _dev_q "$v"
             COMPREPLY+=("$q")
           done
         done
         [[ $files == [fd] ]] && _dev_files "-$files" ;;
  esac
  return 0
}

# _dev: the completion function bash calls on Tab. It splits the specs on the default IFS, set as a local so a value
# the user gave IFS cannot change the split.
_dev() {
  local c o v p path= w i n=0 want= tok t rest u _dev_cur IFS=$' \t\n'  # nosemgrep: bash.lang.security.ifs-tampering.ifs-tampering (local)
  local -a _dev_args
  _dev_unq "${COMP_WORDS[COMP_CWORD]}"
  _dev_cur=$u
  COMPREPLY=()
  _dev_spec ""
  for (( i = 1; i < COMP_CWORD; i++ )); do
    w=${COMP_WORDS[i]}
    if [[ -n $want ]]; then
      [[ $w == = ]] && continue
      want=
      continue
    fi
    case $w in
      -*=*) continue ;;
      -*) [[ " $v " == *" $w="* ]] && want=1
          continue ;;
    esac
    if (( n == 0 )) && [[ -n $c && " $c " == *" $w "* ]]; then
      path="${path:+$path }$w"
      _dev_spec "$path"
      continue
    fi
    _dev_args+=("$w")
    n=$((n + 1))
  done
  if [[ -n $want ]]; then
    w=${COMP_WORDS[COMP_CWORD-1]}
    [[ $w == = ]] && w=${COMP_WORDS[COMP_CWORD-2]}
    tok=
    if [[ " $v " == *" $w="* ]]; then
      tok=" $v "
      tok=${tok#*" $w="}
      tok=${tok%% *}
    fi
    _dev_complete_with "${tok:-n}"
    return 0
  fi
  if [[ $_dev_cur == -* ]]; then
    _dev_add -W "$o" -- "$_dev_cur"
    return 0
  fi
  if [[ -n $c ]]; then
    _dev_add -W "$c" -- "$_dev_cur"
    return 0
  fi
  tok=
  rest="$p "
  i=0
  while [[ $rest == *" "* ]]; do
    t=${rest%% *}
    rest=${rest#* }
    if [[ $t == \** ]]; then
      tok=${t#\*}
      break
    fi
    if (( i == n )); then
      tok=$t
      break
    fi
    i=$((i + 1))
  done
  _dev_complete_with "${tok:-n}"
  return 0
}

_dev_here='tasks steps plans branches worktrees'

# _dev_spec PATH: the commands (c), options (o), options that take a value with what completes it (v), and what
# completes each argument (p) of the dev command PATH.
_dev_spec() {
  c='' o='' v='' p='';
  case "$1" in
    '') c='help ls go alias status clone new adopt open claude codex handoff-import handoff session task note plan flow progress time delivery lesson bug sleep jobs audit report rm mv cp files find grep diff stubs dead team initiative overview standup dashboard config agents calver plugin wt backup sync du free gc canary ci watch watches branch commit rebase push pr run release issue git gh test mcp desktop crew ext impeccable visual doctor install docs sec diagram setup prompt update docker version completion' o='-h --help' ;;
    'help') o='-h --help' ;;
    'ls') o='-h --help --offline --names --all --json' ;;
    'go') o='-h --help' p='l:projects:-:: l:worktrees:@1::' ;;
    'alias') o='-h --help --move' p='c:rm l:projects:-::' ;;
    'status') o='-h --help --json --all' p='l:projects:-::' ;;
    'clone') o='-h --help' p='l:projects:ids::' ;;
    'new') o='-h --help --github --owner --public --no-git' v='--owner=n' p='n' ;;
    'adopt') o='-h --help' p='d' ;;
    'open') o='-h --help' p='l:projects:-::' ;;
    'claude') o='-h --help -w --worktree' v='-w=l:worktrees:@1:: --worktree=l:worktrees:@1::' p='l:projects:-:: *n' ;;
    'codex') o='-h --help -w --worktree' v='-w=l:worktrees:@1:: --worktree=l:worktrees:@1::' p='l:projects:-:: *n' ;;
    'handoff-import') o='-h --help --slug --dry-run' v='--slug=n' p='d' ;;
    'handoff') o='-h --help --edit --path --log --agent' v='--log=n --agent=n' p='l:projects:-::' ;;
    'session') o='-h --help --session --latest -p --project --for-chat --provider --from --members --all --json --urgent --why --for --queue --options --recommend --text-file --stdin --request-id --cursor --sha256 --generation' v='--session=n -p=l:projects:ids:: --project=l:projects:ids:: --provider=n --from=n --why=n --for=n --options=n --recommend=n --text-file=n --request-id=n --cursor=n --sha256=n --generation=n' p='c:brief,carry,compactions,forget,ls,tell,ask,answer,inbox,read,ack,replay,claim,release,claims,escalate,escalations n *n' ;;
    'task') c='add start claim release done block unblock cancel reopen show history link delegate move edit reconcile ls' o='-h --help -p --project -i --initiative --all' v='-p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' ;;
    'task add') o='-h --help --now --next --later --type --priority --due --body --why --claim --done --no-template -p --project -i --initiative' v='--type=c:task,feature,bug,spike --priority=c:high,normal,low --due=n --body=n --why=n --done=n -p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' p='*n' ;;
    'task start') o='-h --help --why -p --project -i --initiative' v='--why=n -p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' p='*l:tasks:-::' ;;
    'task claim') o='-h --help --why -p --project -i --initiative' v='--why=n -p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' p='*l:tasks:-::' ;;
    'task release') o='-h --help --why -p --project -i --initiative' v='--why=n -p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' p='*l:tasks:-::' ;;
    'task done') o='-h --help --why -p --project -i --initiative' v='--why=n -p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' p='*l:tasks:-::' ;;
    'task block') o='-h --help --why -p --project -i --initiative' v='--why=n -p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' p='*l:tasks:-::' ;;
    'task unblock') o='-h --help --why -p --project -i --initiative' v='--why=n -p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' p='*l:tasks:-::' ;;
    'task cancel') o='-h --help --why -p --project -i --initiative' v='--why=n -p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' p='*l:tasks:-::' ;;
    'task reopen') o='-h --help --why -p --project -i --initiative' v='--why=n -p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' p='*l:tasks:all::' ;;
    'task show') o='-h --help --why -p --project -i --initiative' v='--why=n -p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' p='*l:tasks:all::' ;;
    'task history') o='-h --help --why -p --project -i --initiative' v='--why=n -p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' p='*l:tasks:all::' ;;
    'task link') o='-h --help --to --why -p --project -i --initiative' v='--to=l:initiatives:-:: --why=n -p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' p='*l:tasks:-::' ;;
    'task delegate') o='-h --help --to --why --due --no-copy -p --project -i --initiative' v='--to=n --why=n --due=n -p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' p='*l:tasks:-::' ;;
    'task move') o='-h --help --to --why -p --project -i --initiative' v='--to=c:now,next,later --why=n -p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' p='*l:tasks:-::' ;;
    'task edit') o='-h --help --title --body-file --priority --due --why -p --project -i --initiative' v='--title=n --body-file=f --priority=c:high,normal,low --due=n --why=n -p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' p='*l:tasks:-::' ;;
    'task reconcile') o='-h --help --apply --json -p --project -i --initiative' v='-p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' ;;
    'task ls') o='-h --help --all -p --project -i --initiative' v='-p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' ;;
    'note') o='-h --help -p --project -i --initiative' v='-p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' p='c:set *n' ;;
    'plan') c='new revise approve supersede ls' o='-h --help -p --project -i --initiative' v='-p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' ;;
    'plan new') o='-h --help --kind -p --project -i --initiative' v='--kind=c:plan,spec,spike,bugfix,adr,architecture,decisions,differences,alignment,gate -p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' p='*n' ;;
    'plan revise') o='-h --help --why -p --project -i --initiative' v='--why=n -p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' p='l:plans:-::' ;;
    'plan approve') o='-h --help --why -p --project -i --initiative' v='--why=n -p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' p='l:plans:-::' ;;
    'plan supersede') o='-h --help --why -p --project -i --initiative' v='--why=n -p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' p='l:plans:-::' ;;
    'plan ls') o='-h --help -p --project -i --initiative' v='-p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' ;;
    'flow') c='size map check decisions change promise topic' o='-h --help' ;;
    'flow size') o='-h --help --risk --why' v='--risk=n --why=n' p='c:fix,feature,product' ;;
    'flow map') o='-h --help --age' ;;
    'flow check') o='-h --help --tests --json' v='--tests=f' p='*n' ;;
    'flow decisions') o='-h --help' p='n' ;;
    'flow change') o='-h --help --steps' v='--steps=n' p='*n' ;;
    'flow promise') o='-h --help --step' v='--step=n' p='*n' ;;
    'flow topic') c='close reopen' o='-h --help' ;;
    'flow topic close') o='-h --help --words --said' v='--words=n --said=n' p='*n' ;;
    'flow topic reopen') o='-h --help --why' v='--why=n' p='n' ;;
    'progress') c='start note step block done assign begin add reopen skip confirm show history time' o='-h --help' ;;
    'progress start') o='-h --help --steps --estimate --mode --plan --size --risk --replace --why' v='--steps=n --estimate=n --mode=c:guided,auto --plan=n --size=c:fix,feature,product --risk=n --why=n' p='*n' ;;
    'progress note') o='-h --help --next --step --check' v='--next=n --step=l:steps:-:: --check=n' p='*n' ;;
    'progress step') o='-h --help --next --check --step --force --no-check --approves' v='--next=n --check=n --step=l:steps:-:: --approves=l:steps:-::' p='*n' ;;
    'progress block') o='-h --help --next --check --step --force' v='--next=n --check=n --step=l:steps:-::' p='*n' ;;
    'progress done') o='-h --help --next --check --step --force --why' v='--next=n --check=n --step=l:steps:-:: --why=n' p='*n' ;;
    'progress assign') o='-h --help --to --scope --why --activity -v --verbose' v='--to=l:crew:-:: --scope=n --why=n --activity=l:activities:-::' p='l:steps:-::' ;;
    'progress begin') o='-h --help --why -v --verbose' v='--why=n' p='l:steps:-::' ;;
    'progress add') o='-h --help --why -v --verbose' v='--why=n' p='*n' ;;
    'progress reopen') o='-h --help --why -v --verbose' v='--why=n' p='l:steps:-::' ;;
    'progress skip') o='-h --help --why -v --verbose' v='--why=n' p='l:steps:-::' ;;
    'progress confirm') o='-h --help --why -v --verbose' v='--why=n' p='l:steps:-::' ;;
    'progress show') o='-h --help --state --step --json' v='--state=c:pending,running,blocked,unverified,done,skipped --step=l:steps:-::' ;;
    'progress history') o='-h --help --step' v='--step=l:steps:-::' ;;
    'progress time') o='-h --help --days -p --project' v='--days=n -p=l:projects:-:: --project=l:projects:-::' ;;
    'time') o='-h --help --days -p --project' v='--days=n -p=l:projects:-:: --project=l:projects:-::' ;;
    'delivery') c='apply' o='-h --help -p --project -i --initiative --json' v='-p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' ;;
    'delivery apply') o='-h --help --set --why --tasks -p --project -i --initiative' v='--set=n --why=n -p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' ;;
    'lesson') c='add anchor show recur retire restore prevent supersede release scan review lint eval ls' o='-h --help -p --project -i --initiative --global --all --search' v='-p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-:: --search=n' ;;
    'lesson add') o='-h --help --kind --severity --happened --cause --fix --prevent --detect --evidence --tag --retire-when --why --new --file --command --activity --error --stack -p --project -i --initiative --global' v='--kind=c:bug,mistake,process,tooling,security,performance,design --severity=c:low,medium,high --happened=n --cause=n --fix=n --prevent=n --detect=n --evidence=n --tag=n --retire-when=n --why=n --file=n --command=n --activity=l:activities:-:: --error=n --stack=n -p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' p='*n' ;;
    'lesson anchor') o='-h --help --why --file --command --activity --error --stack -p --project -i --initiative --global' v='--why=n --file=n --command=n --activity=l:activities:-:: --error=n --stack=n -p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' p='*n' ;;
    'lesson show') o='-h --help --evidence --why -p --project -i --initiative --global' v='--evidence=n --why=n -p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' p='*n' ;;
    'lesson recur') o='-h --help --evidence --why -p --project -i --initiative --global' v='--evidence=n --why=n -p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' p='*n' ;;
    'lesson retire') o='-h --help --evidence --why -p --project -i --initiative --global' v='--evidence=n --why=n -p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' p='*n' ;;
    'lesson restore') o='-h --help --evidence --why -p --project -i --initiative --global' v='--evidence=n --why=n -p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' p='*n' ;;
    'lesson prevent') o='-h --help --by --ref --match --error --why -p --project -i --initiative --global' v='--by=c:test,lint,type,skill,ci,rule,doc --ref=n --match=n --error=n --why=n -p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' p='*n' ;;
    'lesson supersede') o='-h --help --by --why -p --project -i --initiative --global' v='--by=n --why=n -p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' p='n' ;;
    'lesson release') o='-h --help --why -p --project -i --initiative --global' v='--why=n -p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' p='n' ;;
    'lesson scan') o='-h --help --days -p --project -i --initiative --global' v='--days=n -p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' ;;
    'lesson review') o='-h --help --untraced -p --project -i --initiative --global' v='-p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' ;;
    'lesson lint') o='-h --help -p --project -i --initiative --global' v='-p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' ;;
    'lesson eval') o='-h --help --days -p --project -i --initiative --global' v='--days=n -p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' ;;
    'lesson ls') o='-h --help -p --project -i --initiative --global' v='-p=l:projects:-:: --project=l:projects:-:: -i=l:initiatives:-:: --initiative=l:initiatives:-::' ;;
    'bug') c='ls show search report detour top sync pending send drop confirm share' o='-h --help' ;;
    'bug ls') o='-h --help --open --fixed --kind --mine --local' v='--kind=c:crash,hook,guard,command' ;;
    'bug show') o='-h --help' p='n' ;;
    'bug search') o='-h --help' p='*n' ;;
    'bug report') o='-h --help --title --body --security' v='--title=n --body=n' p='n' ;;
    'bug detour') o='-h --help --hint --dev --text' v='--hint=n --dev=n --text=n' p='n' ;;
    'bug top') o='-h --help --task' ;;
    'bug sync') o='-h --help' ;;
    'bug pending') o='-h --help' ;;
    'bug send') o='-h --help' p='n' ;;
    'bug drop') o='-h --help --old-format' p='n' ;;
    'bug confirm') o='-h --help' p='n n' ;;
    'bug share') o='-h --help' p='c:on,reports,off' ;;
    'sleep') o='-h --help --dry-run --quiet' ;;
    'jobs') c='ls install show run enable disable logs set journal' o='-h --help' ;;
    'jobs ls') o='-h --help' ;;
    'jobs install') o='-h --help' ;;
    'jobs show') o='-h --help --why -n --lines' v='--why=n -n=n --lines=n' p='n' ;;
    'jobs run') o='-h --help --why -n --lines' v='--why=n -n=n --lines=n' p='n' ;;
    'jobs enable') o='-h --help --why -n --lines' v='--why=n -n=n --lines=n' p='n' ;;
    'jobs disable') o='-h --help --why -n --lines' v='--why=n -n=n --lines=n' p='n' ;;
    'jobs logs') o='-h --help --why -n --lines' v='--why=n -n=n --lines=n' p='n' ;;
    'jobs set') o='-h --help --every --at --weekly --why' v='--every=n --at=n --weekly=n --why=n' p='n' ;;
    'jobs journal') o='-h --help --days -n --lines' v='--days=n -n=n --lines=n' ;;
    'audit') o='-h --help --days --since --until --action --actor -p --project --member --category --severity --outcome --grep --team --format --json -o --out -n --lines --quiet' v='--days=n --since=n --until=n --action=n --actor=n -p=l:projects:ids:: --project=l:projects:ids:: --member=l:crew:-:: --category=c:change,decision,refusal,security,lifecycle,job,release,data,config --severity=c:info,notice,warning,critical --outcome=c:ok,blocked,failed,recorded --grep=n --format=n -o=f --out=f -n=n --lines=n' p='c:verify,export,show,stats,config n' ;;
    'report') o='-h --help --days -i --initiative -p --project -o --out' v='--days=n -i=l:initiatives:-:: --initiative=l:initiatives:-:: -p=l:projects:-:: --project=l:projects:-:: -o=f --out=f' ;;
    'rm') o='-h --help -r -R --recursive -f --tracked --discard --force-in-use --outside --dry-run --why --undo --list' v='--why=n --undo=n' p='*f' ;;
    'mv') o='-h --help -f --force --dry-run --cross' p='*f' ;;
    'cp') o='-h --help -f --force --dry-run -r -R --recursive --skip-heavy --include-heavy' p='*f' ;;
    'files') o='-h --help -d --depth --all --max --json' v='-d=n --depth=n --max=n' p='d' ;;
    'find') o='-h --help -e --ext -t --type -g --glob --regex -p --full-path --changed --since --size --all --max --json' v='-e=n --ext=n -t=c:f,d --type=c:f,d --since=n --size=n --max=n' p='n d' ;;
    'grep') o='-h --help -i --ignore-case -s --case-sensitive -F --fixed -w --word -g --glob -t --type -l --files -C --context --count --max --max-per-file --all --ast --lang --json' v='-g=n --glob=n -t=n --type=n -C=n --context=n --max=n --max-per-file=n --lang=n' p='n *f' ;;
    'diff') o='-h --help --staged --cached --word --names --syntax -U --unified --max --fold --no-index' v='-U=n --unified=n --max=n --fold=n' p='*l:branches:-::f' ;;
    'stubs') o='-h --help --staged --since --all --json -p --project' v='--since=l:branches:-:: -p=l:projects:-:: --project=l:projects:-::' p='*f' ;;
    'dead') o='-h --help --changed --all --duplicates --accept --baseline --why --prune --json' v='--accept=n --why=n' p='*f' ;;
    'team') o='-h --help --hours' v='--hours=n' ;;
    'initiative') c='new add rm ls show' o='-h --help' ;;
    'initiative new') o='-h --help --title --projects' v='--title=n --projects=l:projects:ids::' p='n' ;;
    'initiative add') o='-h --help' p='l:initiatives:-:: l:projects:-::' ;;
    'initiative rm') o='-h --help' p='l:initiatives:-:: l:projects:-::' ;;
    'initiative ls') o='-h --help' ;;
    'initiative show') o='-h --help' p='l:initiatives:-::' ;;
    'overview') o='-h --help --json --days --all' v='--days=n' ;;
    'standup') o='-h --help --days' v='--days=n' ;;
    'dashboard') o='-h --help --no-open --status --stop --export --path' v='--export=f' ;;
    'config') o='-h --help --quiet --check' p='c:diff,repair,show,edit,validate,lock,unlock,status,set n n' ;;
    'agents') o='-h --help --section --json --model -v --verbose' v='--section=n --model=n' p='c:status,test,rules c:claude,codex,all' ;;
    'calver') o='-h --help --next' ;;
    'plugin') o='-h --help' p='c:validate' ;;
    'wt') c='new ls rm' o='-h --help' ;;
    'wt new') o='-h --help --base --repo --no-deps' v='--base=l:branches:-:: --repo=l:projects:-::' p='n' ;;
    'wt ls') o='-h --help --all' ;;
    'wt rm') o='-h --help' p='l:worktrees:-::' ;;
    'backup') o='-h --help --all --accept-ci --public --dry-run -p --project --why --json' v='-p=l:projects:-:: --project=l:projects:-:: --why=n' p='*l:branches:-:policy:' ;;
    'sync') o='-h --help --offline --scheduled --no-push --quiet' ;;
    'du') o='-h --help --refresh --plan --json' p='l:projects:-::' ;;
    'free') o='-h --help --safe -y --yes' p='*n' ;;
    'gc') o='-h --help --safe -y --yes --apply --auto-only -v --verbose' p='*n' ;;
    'canary') o='-h --help --days --limit' v='--days=n --limit=n' ;;
    'ci') o='-h --help -p --project --sha --wait --tag --pr --timeout --quiet --commands --runs --status --branch --all-branches --watch --limit --all-jobs --json --run --mark-passed --note --evidence --dry-run --keep-going --step-timeout --resume --provider --fix --strict --stack --force' v='-p=l:projects:-:: --project=l:projects:-:: --sha=n --tag=n --pr=n --timeout=n --branch=l:branches:-:: --limit=n --note=n --step-timeout=n --provider=c:github,gitlab,bitbucket,azure --stack=c:auto,python,node,java-maven,java-gradle,go,php,docker' p='l:projects:-:status,audit,init,watch,watches:' ;;
    'watch') o='-h --help --wait --for --only --timeout --standby --json' v='--for=c:me --only=m:question,decision,ready,member,ci,notice,peer --timeout=n' ;;
    'watches') o='-h --help --json' ;;
    'branch') c='new rename ls clean prune embargo' o='-h --help' ;;
    'branch new') o='-h --help --ticket --base' v='--ticket=n --base=l:branches:-::' p='n' ;;
    'branch rename') o='-h --help --ticket' v='--ticket=n' p='n' ;;
    'branch ls') o='-h --help --offline --json' ;;
    'branch clean') o='-h --help --offline --json --apply' ;;
    'branch prune') o='-h --help --apply --remote --local --offline --json' ;;
    'branch embargo') o='-h --help --why --until --lift --json' v='--why=n --until=n' p='l:branches:-::' ;;
    'commit') o='-h --help -m --message --why --cause --body --verified --refs --breaking -a --all --amend --wip --unwip' v='-m=n --message=n --why=n --cause=n --body=n --verified=n --refs=n --breaking=n' p='*f' ;;
    'rebase') o='-h --help --base --continue --abort --skip' v='--base=l:branches:-::' ;;
    'push') o='-h --help --force-with-lease --ci-passed --allow-behind --dry-run' ;;
    'pr') c='create view ls checks merge ready comment review diff' o='-h --help' ;;
    'pr create') o='-h --help --title --base --draft --ready --fill --body-file --edit --ci-passed --dry-run --lang' v='--title=n --base=l:branches:-:: --body-file=f --lang=n' ;;
    'pr view') o='-h --help --body --json' p='n' ;;
    'pr ls') o='-h --help --all --all-projects --offline --json' ;;
    'pr checks') o='-h --help --watch --fail-fast --interval --timeout --lines --json' v='--interval=n --timeout=n --lines=n' p='n' ;;
    'pr merge') o='-h --help --squash --merge --rebase --auto --on-local-evidence --why --keep-branch --dry-run' v='--why=n' p='n' ;;
    'pr ready') o='-h --help --ci-passed --lang' v='--lang=n' p='n' ;;
    'pr comment') o='-h --help -m --message --body-file' v='-m=n --message=n --body-file=f' p='n' ;;
    'pr review') o='-h --help -m --message --body-file --approve --request-changes --comment' v='-m=n --message=n --body-file=f' p='n' ;;
    'pr diff') o='-h --help --stat --patch --name-only --json' p='n' ;;
    'run') c='ls view rerun' o='-h --help' ;;
    'run ls') o='-h --help --branch --all-branches --limit --json' v='--branch=l:branches:-:: --limit=n' ;;
    'run view') o='-h --help --failed --lines --json' v='--lines=n' p='n' ;;
    'run rerun') o='-h --help --flaky --all-jobs' v='--flaky=n' p='n' ;;
    'release') o='-h --help --version --notes-file --ci-passed --sign --draft --prerelease --dry-run --why' v='--version=n --notes-file=f --why=n' p='n' ;;
    'issue') c='ls view create' o='-h --help' ;;
    'issue ls') o='-h --help --mine --label --state --limit --json' v='--label=n --state=c:open,closed,all --limit=n' ;;
    'issue view') o='-h --help --comments --json' p='n' ;;
    'issue create') o='-h --help --title --body --body-file --label --assignee' v='--title=n --body=n --body-file=f --label=n --assignee=n' ;;
    'git') o='-h --help -C' v='-C=d' p='*f' ;;
    'gh') o='-h --help' p='*f' ;;
    'test') c='run plan prove red mutants audit' o='-h --help --failed --affected --all --since --runner --json -v --verbose --listed -p --project' v='--since=l:branches:-:: --runner=n -p=l:projects:-:: --project=l:projects:-::' ;;
    'test run') o='-h --help --failed --affected --all --since --runner --json -v --verbose --listed' v='--since=l:branches:-:: --runner=n' p='*f' ;;
    'test plan') o='-h --help --all --since --runner --json --listed' v='--since=l:branches:-:: --runner=n' ;;
    'test prove') o='-h --help --since --runs --only --timeout --isolated-imports --runner --json --listed' v='--since=l:branches:-:: --runs=n --only=n --timeout=n --runner=n' p='*f' ;;
    'test red') o='-h --help --since --show --runner' v='--since=l:branches:-:: --runner=n' p='*f' ;;
    'test mutants') o='-h --help --tests --lines --max --accept --runner' v='--tests=f --lines=n --max=n --accept=n --runner=n' p='*n' ;;
    'test audit') o='-h --help --changed --since --json --min-severity --rule' v='--since=l:branches:-:: --min-severity=c:low,medium,high --rule=c:debug-output,duplicate-test,empty-test,mock-only,no-assertion,no-production-reference,skipped-without-reason,sleep-in-test,smoke-only,snapshot-only,swallowed-failure,trivial-assertion,vague-name' p='*f' ;;
    'mcp') o='-h --help' ;;
    'desktop') o='-h --help --no-validate --json' p='c:pack,status' ;;
    'crew') c='raci set history rules graph show brief sync ask answer read ack inbox mode decide withdraw decisions route delegate decline owner next' o='-h --help --json --latest' ;;
    'crew raci') o='-h --help --set --why --markdown' v='--set=n --why=n' p='l:activities,crew:-::' ;;
    'crew set') o='-h --help --why' v='--why=n' p='l:crew:-:: n *n' ;;
    'crew history') o='-h --help' ;;
    'crew rules') o='-h --help' ;;
    'crew graph') o='-h --help --global --latest --all --mermaid --json' ;;
    'crew show') o='-h --help' p='*l:crew:-::' ;;
    'crew brief') o='-h --help --scope --step --activity' v='--scope=n --step=l:steps:-:: --activity=l:activities:-::' p='l:crew:-:: *n' ;;
    'crew sync') o='-h --help --check' ;;
    'crew ask') o='-h --help --text-file --stdin --request-id --to --pending-launch --decision --options --why --recommend --class --approves' v='--text-file=n --request-id=n --to=l:crew:-:: --options=n --why=n --recommend=n --class=c:take,tell,show,mine --approves=l:steps:-::' p='*n' ;;
    'crew answer') o='-h --help --text-file --stdin --request-id' v='--text-file=n --request-id=n' p='n *n' ;;
    'crew read') o='-h --help --cursor --json' v='--cursor=n' p='n' ;;
    'crew ack') o='-h --help --sha256 --generation' v='--sha256=n --generation=n' p='n' ;;
    'crew inbox') o='-h --help --cursor --json --all' v='--cursor=n' ;;
    'crew mode') o='-h --help' p='c:guided,auto,inherit' ;;
    'crew decide') o='-h --help' p='n *n' ;;
    'crew withdraw') o='-h --help --why' v='--why=n' p='n' ;;
    'crew decisions') o='-h --help --pending --ask --json' v='--ask=n' ;;
    'crew route') o='-h --help --files --plan --apply' v='--files=n' p='*n' ;;
    'crew delegate') o='-h --help --to --scope --after --estimate --files' v='--to=l:crew:-:: --scope=n --after=l:steps:-:: --estimate=n --files=n' p='*n' ;;
    'crew decline') o='-h --help --why' v='--why=n' p='*l:steps:-::' ;;
    'crew owner') o='-h --help --json' p='*f' ;;
    'crew next') o='-h --help --first --why' v='--first=l:steps:-:: --why=n' ;;
    'ext') c='ls outdated update add remove enable disable ack' o='-h --help' ;;
    'ext ls') o='-h --help --agent --all --json -v --verbose' v='--agent=c:claude,codex' ;;
    'ext outdated') o='-h --help --agent --json' v='--agent=c:claude,codex' p='n' ;;
    'ext update') o='-h --help --to --why --agent --apply' v='--to=n --why=n --agent=c:claude,codex' p='n' ;;
    'ext add') o='-h --help --agent --repo --ref --path --url --license --why --team --command' v='--agent=c:claude,codex --repo=n --ref=n --path=f --url=n --license=n --why=n --command=n' p='c:plugin,skill,mcp n' ;;
    'ext remove') o='-h --help --agent --why --team' v='--agent=c:claude,codex --why=n' p='n' ;;
    'ext enable') o='-h --help --agent --why --project' v='--agent=c:claude,codex --why=n' p='n' ;;
    'ext disable') o='-h --help --agent --why --project' v='--agent=c:claude,codex --why=n' p='n' ;;
    'ext ack') o='-h --help' ;;
    'impeccable') o='-h --help' p='*n' ;;
    'visual') c='start screen component journey section product map capture check signal pass describe marks judge finding verify compare report share scrub ls' o='-h --help -p --project' v='-p=l:projects:-:: --project=l:projects:-::' ;;
    'visual start') o='-h --help -p --project --scope --task --mode --viewport --theme --state --include' v='-p=l:projects:-:: --project=l:projects:-:: --scope=c:screen,component,journey,section,product --task=n --mode=c:operate,read,persuade,experience --viewport=n --theme=c:light,dark --state=n --include=n' p='n' ;;
    'visual screen') o='-h --help -p --project --page --state --node --viewport --theme --dpr --do --storage-state --data --clock --locale --timezone --forced-colors --contrast --vision --pages --mask --css --remote --no-check --audit' v='-p=l:projects:-:: --project=l:projects:-:: --page=n --state=n --node=n --viewport=n --theme=c:light,dark --dpr=c:1,2 --do=n --storage-state=n --data=n --clock=n --locale=n --timezone=n --contrast=c:more,no-preference --vision=c:deuteranopia,protanopia,tritanopia,achromatopsia,blurred --pages=n --mask=n --css=n --audit=n' p='n' ;;
    'visual component') o='-h --help -p --project --element --states --state-do --state --node --viewport --theme --dpr --do --storage-state --data --clock --locale --timezone --forced-colors --contrast --vision --mask --css --remote --no-check --audit' v='-p=l:projects:-:: --project=l:projects:-:: --element=n --states=n --state-do=n --state=n --node=n --viewport=n --theme=c:light,dark --dpr=c:1,2 --do=n --storage-state=n --data=n --clock=n --locale=n --timezone=n --contrast=c:more,no-preference --vision=c:deuteranopia,protanopia,tritanopia,achromatopsia,blurred --mask=n --css=n --audit=n' p='n' ;;
    'visual journey') c='walk' o='-h --help -p --project' v='-p=l:projects:-:: --project=l:projects:-::' ;;
    'visual journey walk') o='-h --help -p --project --path --base --state --node --viewport --theme --dpr --do --storage-state --data --clock --locale --timezone --forced-colors --contrast --vision --mask --css --remote --no-check --audit' v='-p=l:projects:-:: --project=l:projects:-:: --path=f --base=n --state=n --node=n --viewport=n --theme=c:light,dark --dpr=c:1,2 --do=n --storage-state=n --data=n --clock=n --locale=n --timezone=n --contrast=c:more,no-preference --vision=c:deuteranopia,protanopia,tritanopia,achromatopsia,blurred --mask=n --css=n --audit=n' p='n' ;;
    'visual section') o='-h --help -p --project --within --depth --max --avoid --exclude --storage-state --do --remote --audit --viewport --theme' v='-p=l:projects:-:: --project=l:projects:-:: --within=n --depth=n --max=n --avoid=n --exclude=n --storage-state=n --do=n --audit=n --viewport=n --theme=c:light,dark' p='n' ;;
    'visual product') o='-h --help -p --project --within --depth --max --avoid --exclude --storage-state --do --remote --audit --viewport --theme --pages' v='-p=l:projects:-:: --project=l:projects:-:: --within=n --depth=n --max=n --avoid=n --exclude=n --storage-state=n --do=n --audit=n --viewport=n --theme=c:light,dark --pages=n' p='n' ;;
    'visual map') c='crawl show node edge journey state concept component remove apply attach check draw' o='-h --help -p --project' v='-p=l:projects:-:: --project=l:projects:-::' ;;
    'visual map crawl') o='-h --help -p --project --within --depth --max --avoid --exclude --storage-state --do --remote' v='-p=l:projects:-:: --project=l:projects:-:: --within=n --depth=n --max=n --avoid=n --exclude=n --storage-state=n --do=n' p='n' ;;
    'visual map show') o='-h --help -p --project --json --version' v='-p=l:projects:-:: --project=l:projects:-:: --version=n' ;;
    'visual map node') c='add' o='-h --help -p --project' v='-p=l:projects:-:: --project=l:projects:-::' ;;
    'visual map node add') o='-h --help -p --project --title --route --page --kind --final --why' v='-p=l:projects:-:: --project=l:projects:-:: --title=n --route=n --page=n --kind=c:screen,overlay,page,slide,external --why=n' p='n' ;;
    'visual map edge') c='add' o='-h --help -p --project' v='-p=l:projects:-:: --project=l:projects:-::' ;;
    'visual map edge add') o='-h --help -p --project --trigger --kind --when --why' v='-p=l:projects:-:: --project=l:projects:-:: --trigger=n --kind=c:nav,action,submit,redirect,back,next,external --when=n --why=n' p='n n' ;;
    'visual map journey') c='add' o='-h --help -p --project' v='-p=l:projects:-:: --project=l:projects:-::' ;;
    'visual map journey add') o='-h --help -p --project --actor --task --path --do --expect --decision --budget --keeps --why' v='-p=l:projects:-:: --project=l:projects:-:: --actor=n --task=n --path=f --do=n --expect=n --decision=n --budget=n --keeps=n --why=n' p='n' ;;
    'visual map state') c='add' o='-h --help -p --project' v='-p=l:projects:-:: --project=l:projects:-::' ;;
    'visual map state add') o='-h --help -p --project --from --on --why' v='-p=l:projects:-:: --project=l:projects:-:: --from=n --on=n --why=n' p='n n' ;;
    'visual map concept') c='add' o='-h --help -p --project' v='-p=l:projects:-:: --project=l:projects:-::' ;;
    'visual map concept add') o='-h --help -p --project --relates --label --why' v='-p=l:projects:-:: --project=l:projects:-:: --relates=n --label=n --why=n' p='n' ;;
    'visual map component') c='add' o='-h --help -p --project' v='-p=l:projects:-:: --project=l:projects:-::' ;;
    'visual map component add') o='-h --help -p --project --selector --why' v='-p=l:projects:-:: --project=l:projects:-:: --selector=n --why=n' p='n' ;;
    'visual map remove') o='-h --help -p --project --why' v='-p=l:projects:-:: --project=l:projects:-:: --why=n' p='n' ;;
    'visual map apply') o='-h --help -p --project --why' v='-p=l:projects:-:: --project=l:projects:-:: --why=n' p='n' ;;
    'visual map attach') o='-h --help -p --project --choose' v='-p=l:projects:-:: --project=l:projects:-:: --choose=n' ;;
    'visual map check') o='-h --help -p --project --audit' v='-p=l:projects:-:: --project=l:projects:-:: --audit=n' ;;
    'visual map draw') o='-h --help -p --project --journey --section' v='-p=l:projects:-:: --project=l:projects:-:: --journey=n --section=n' ;;
    'visual capture') o='-h --help -p --project --again --remove --move --why --state --node --viewport --theme --dpr --do --storage-state --data --clock --locale --timezone --forced-colors --contrast --vision --pages --mask --css --remote --no-check --audit' v='-p=l:projects:-:: --project=l:projects:-:: --again=n --why=n --state=n --node=n --viewport=n --theme=c:light,dark --dpr=c:1,2 --do=n --storage-state=n --data=n --clock=n --locale=n --timezone=n --contrast=c:more,no-preference --vision=c:deuteranopia,protanopia,tritanopia,achromatopsia,blurred --pages=n --mask=n --css=n --audit=n' p='n' ;;
    'visual check') o='-h --help -p --project --only --viewport --theme --do --next --remote' v='-p=l:projects:-:: --project=l:projects:-:: --only=n --viewport=n --theme=c:light,dark --do=n --next=n' p='n' ;;
    'visual signal') c='ls dismiss' o='-h --help -p --project' v='-p=l:projects:-:: --project=l:projects:-::' ;;
    'visual signal ls') o='-h --help -p --project --untriaged' v='-p=l:projects:-:: --project=l:projects:-::' p='n' ;;
    'visual signal dismiss') o='-h --help -p --project --check --rule --audit --why --model' v='-p=l:projects:-:: --project=l:projects:-:: --check=n --rule=n --audit=n --why=n --model=n' p='n' ;;
    'visual pass') o='-h --help -p --project --clean --na --covered-by' v='-p=l:projects:-:: --project=l:projects:-:: --clean=n --na=n --covered-by=n' p='n n' ;;
    'visual describe') o='-h --help -p --project --outline --interactive --regions --json' v='-p=l:projects:-:: --project=l:projects:-::' p='n' ;;
    'visual marks') o='-h --help -p --project --tier' v='-p=l:projects:-:: --project=l:projects:-:: --tier=c:high,standard' p='n' ;;
    'visual judge') o='-h --help -p --project --pass --first-look --note --model' v='-p=l:projects:-:: --project=l:projects:-:: --pass=n --first-look=n --note=n --model=n' p='n' ;;
    'visual finding') c='add ls show set move close task' o='-h --help -p --project' v='-p=l:projects:-:: --project=l:projects:-::' ;;
    'visual finding add') o='-h --help -p --project --element --mark --selector --region --from --page --node --edge --journey --evidence-capture --pass --rule --severity --title --impact --evidence --fix --guide --root --audit' v='-p=l:projects:-:: --project=l:projects:-:: --element=n --mark=n --selector=n --region=n --from=n --page=n --node=n --edge=n --journey=n --evidence-capture=n --pass=n --rule=n --severity=c:P0,P1,P2,P3 --title=n --impact=n --evidence=n --fix=n --guide=n --root=n --audit=n' p='n' ;;
    'visual finding ls') o='-h --help -p --project --status --severity --pass --audit --json' v='-p=l:projects:-:: --project=l:projects:-:: --status=n --severity=n --pass=n --audit=n' ;;
    'visual finding show') o='-h --help -p --project --json' v='-p=l:projects:-:: --project=l:projects:-::' p='n' ;;
    'visual finding set') o='-h --help -p --project --status --why --commit --severity --root' v='-p=l:projects:-:: --project=l:projects:-:: --status=n --why=n --commit=n --severity=n --root=n' p='n' ;;
    'visual finding move') o='-h --help -p --project --to --element --mark --selector --region --why' v='-p=l:projects:-:: --project=l:projects:-:: --to=n --element=n --mark=n --selector=n --region=n --why=n' p='n' ;;
    'visual finding close') o='-h --help -p --project --as --why --of --decision' v='-p=l:projects:-:: --project=l:projects:-:: --as=n --why=n --of=n --decision=n' p='n' ;;
    'visual finding task') o='-h --help -p --project' v='-p=l:projects:-:: --project=l:projects:-::' p='n' ;;
    'visual verify') o='-h --help -p --project --accept --route --on --why --remote' v='-p=l:projects:-:: --project=l:projects:-:: --route=n --on=n --why=n' p='n' ;;
    'visual compare') o='-h --help -p --project' v='-p=l:projects:-:: --project=l:projects:-::' p='n n' ;;
    'visual report') o='-h --help -p --project --md --open' v='-p=l:projects:-:: --project=l:projects:-::' p='n' ;;
    'visual share') o='-h --help -p --project' v='-p=l:projects:-:: --project=l:projects:-::' p='n' ;;
    'visual scrub') o='-h --help -p --project --apply --all' v='-p=l:projects:-:: --project=l:projects:-::' ;;
    'visual ls') o='-h --help -p --project --json' v='-p=l:projects:-:: --project=l:projects:-::' ;;
    'doctor') o='-h --help' ;;
    'install') o='-h --help --only --version --unverified --why --check-pin --skip-packages --yes -y --commit-template' v='--only=m:config,tools,cli,git,handoff,instructions,skills,claude,codex,desktop,docker,docs,launchd,prompt,shell,bugs --version=l:versions:-:: --why=n --commit-template=c:yes,no' ;;
    'docs') o='-h --help --online --fix --no-prose' p='c:check *f' ;;
    'sec') o='-h --help --history --config -v --verbose' v='--config=n' p='c:scan l:projects:-::' ;;
    'diagram') o='-h --help' p='*l:-:-:render,check,new:f' ;;
    'setup') o='-h --help --remove -y --yes --skip-packages --resume --preview' p='c:prompt,commit-template,shell' ;;
    'prompt') o='-h --help' p='c:refresh' ;;
    'update') o='-h --help --check --quiet --record --yes -y' ;;
    'docker') o='-h --help --delete' p='c:up,down,status,trim,volumes,prune,autostart-on,autostart-off' ;;
    'version') o='-h --help' ;;
    'completion') o='-h --help' p='c:zsh,bash' ;;
  esac
}

complete -F _dev dev
