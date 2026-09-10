#!/usr/bin/env bash
# acc_project_env.sh — keep the current checkout available to interactive ACC shells.
#
# The generated ACC environment sources this file. It deliberately uses ACC-prefixed
# variables so project-specific names cannot overwrite variables owned by another
# application, such as Phrase Automation's PHRASE_AUTOMATION_PROJECT_DIR.

# acc_update_project_env — export the current checkout and its project-specific path.
acc_update_project_env() {
  local current_dir="${PWD:-}"
  local project_dir="${current_dir}"
  local git_root=""
  local project_name=""
  local variable_stem=""
  local project_variable=""

  if [ -z "$current_dir" ]; then
    current_dir="$(pwd -P)"
    project_dir="$current_dir"
  fi

  git_root="$(git -C "$current_dir" rev-parse --show-toplevel 2>/dev/null || true)"
  if [ -n "$git_root" ]; then
    project_dir="$git_root"
  fi
  project_dir="$(cd -- "$project_dir" 2>/dev/null && pwd -P)" || project_dir="$current_dir"

  project_name="${project_dir##*/}"
  [ -n "$project_name" ] || project_name="current"
  variable_stem="${project_name^^}"
  variable_stem="${variable_stem//[^A-Z0-9_]/_}"
  [ -n "$variable_stem" ] || variable_stem="CURRENT"
  case "$variable_stem" in
    [0-9]*) variable_stem="_$variable_stem" ;;
  esac

  project_variable="ACC_${variable_stem}_DIR"
  if [ "$project_variable" = "ACC_PROJECT_DIR" ]; then
    project_variable="ACC_CURRENT_PROJECT_DIR"
  fi

  export ACC_PROJECT_DIR="$project_dir"
  export ACC_PROJECT_NAME="$project_name"
  printf -v "$project_variable" '%s' "$project_dir"
  export "$project_variable"
  export ACC_PROJECT_VARIABLE="$project_variable"
}

# acc_install_project_env_prompt_hook — refresh project variables before each Bash prompt.
acc_install_project_env_prompt_hook() {
  local prompt_declaration=""
  prompt_declaration="$(declare -p PROMPT_COMMAND 2>/dev/null || true)"

  if [[ "$prompt_declaration" == "declare -a"* ]]; then
    local prompt_command=""
    for prompt_command in "${PROMPT_COMMAND[@]}"; do
      [ "$prompt_command" = "acc_update_project_env" ] && return 0
    done
    PROMPT_COMMAND=(acc_update_project_env "${PROMPT_COMMAND[@]}")
    return 0
  fi

  case ";${PROMPT_COMMAND:-};" in
    *";acc_update_project_env;"*) ;;
    *) PROMPT_COMMAND="acc_update_project_env${PROMPT_COMMAND:+;$PROMPT_COMMAND}" ;;
  esac
}
