#!/usr/bin/env bash
# Follow an investigation while it runs: one line per trace event. Needs jq.
# Usage: bash scripts/watch-trace.sh runs/<run>     (can be started before the investigation)
set -euo pipefail
dir="${1:?usage: watch-trace.sh <run dir>}"
cols="$(tput cols 2>/dev/null || echo 120)"
tail -n +1 -F -s 0.2 "$dir/trace.jsonl" 2>/dev/null | jq --unbuffered -r --argjson w "$(( cols - 16 ))" '
  def cut($n): gsub("\\s+"; " ") | if length > $n then .[:$n - 3] + "..." else . end;
  def first_sentence: (. // "") | gsub("\\s+"; " ") | (split(". ")[0] // "") | rtrimstr(".");
  def row($color; $tag; $text): "\u001b[\($color)m\(($tag + "              ")[:14])\u001b[0m \($text | cut($w))";
  if .type == "start" then row("1"; "start"; "\(.model.provider) \(.model.model)")
  elif .type == "tool_result" then row("36"; "\(.evidence_id) tool"; "\(.tool) \(.args | if . == {} then "" else tojson end)")
  elif .type == "phase" then row("1;33"; "phase"; (.phase | gsub("_"; " ")) + (if .phase == "observe" then " done: fixed first checks, same for every alert" else "" end))
  elif .type == "model_turn" and .phase == "recommend_json" then row("35"; "model"; "wrote the recommendation, now code checks the fix")
  elif .type == "evidence_reread" then row("36"; "read again"; "\(.evidence_id // "") \(.tool // "")")
  elif .type == "recommendation_check" then
    if (.errors // []) == [] then row("1;32"; "fix check"; "attempt \(.attempt): passed")
    else row("1;31"; "fix check"; "attempt \(.attempt): \(.errors | length) problem(s), sent back to the model") end
  elif .type == "recommendation_fallback" then row("31"; "fallback"; "no fix passed the checks: handed to a person")
  elif .type == "gate" then row("1;33"; "human gate"; "\(.status // .decision // "") by \(.reviewer // "")")
  elif .type == "model_turn" and .phase != "diagnose" then row("35"; "model"; (if .thinking != "" then .thinking else .text end | first_sentence))
  elif .type == "model_turn" then row("35"; "model"; "wrote the diagnosis, now code checks every quote")
  elif .type == "hypotheses" then (.hypotheses[] | row("33"; "\(.id) \(.status // "")"; .statement // ""))
  elif .type == "playbook" then row("94"; "playbooks"; .ids | join(", "))
  elif .type == "validation" then
    if .errors == [] then row("1;32"; "quote check"; "attempt \(.attempt): passed")
    else row("1;31"; "quote check"; "attempt \(.attempt): \(.errors | length) problem(s), sent back to the model") end
  elif .type == "loop" then row("1;33"; "loop back"; "returning to investigation once")
  elif .type == "warning" then row("31"; "warning"; .kind // "")
  elif .type == "end" then row("1;32"; "end"; "\(.usage.tool_calls) tool calls, \(.usage.llm_calls) model calls")
  else empty end'
