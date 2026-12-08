#!/usr/bin/env bash
# Smoke test of a running reminder-light server against docs/api.md.
#
# Usage:
#   SERVER=https://light.example.com bash server/smoke_test.sh
#
# SERVER is the bare origin (no /api, no trailing slash).
# Tokens come from DEVICE_TOKEN and ADMIN_TOKEN if set; otherwise they are read from
# AWS SSM (/reminder-light/device-token and /reminder-light/admin-token, region
# AWS_REGION, default us-east-1). Tokens are never printed.
#
# Side effects on the server: one completion with a "smoke-<epoch>" reminder_id is
# recorded, and the light is changed during the run, then restored to its starting state.
# The script refuses to run unless the light is off (set SMOKE_FORCE=1 to override).
#
# Exit code: 0 if every check passes, 1 otherwise.
set -u

SERVER=${SERVER:?set SERVER to the bare origin, for example https://light.example.com}
SERVER=${SERVER%/}
REGION=${AWS_REGION:-us-east-1}

ssm_get() {
  MSYS_NO_PATHCONV=1 aws ssm get-parameter --region "$REGION" --name "$1" \
    --with-decryption --query Parameter.Value --output text
}
if [ -z "${DEVICE_TOKEN:-}" ]; then
  DEVICE_TOKEN=$(ssm_get /reminder-light/device-token) || { echo "cannot read device token from SSM; set DEVICE_TOKEN" >&2; exit 1; }
fi
if [ -z "${ADMIN_TOKEN:-}" ]; then
  ADMIN_TOKEN=$(ssm_get /reminder-light/admin-token) || { echo "cannot read admin token from SSM; set ADMIN_TOKEN" >&2; exit 1; }
fi

BODY=$(mktemp)
trap 'rm -f "$BODY"' EXIT
RID="smoke-$(date +%s)"
pass=0
fail=0

# request METHOD PATH TOKEN [BODY] -> prints the HTTP code; reply body goes to $BODY
request() {
  local args=(-s -o "$BODY" -w '%{http_code}' -X "$1" --max-time 15)
  [ -n "$3" ] && args+=(-H "Authorization: Bearer $3")
  [ -n "${4:-}" ] && args+=(-H 'Content-Type: application/json' --data-binary "$4")
  curl "${args[@]}" "$SERVER$2"
}

# result NAME OK DETAIL
result() {
  if [ "$2" = 1 ]; then pass=$((pass + 1)); r=PASS; else fail=$((fail + 1)); r=FAIL; fi
  printf '%s  %-40s %s\n' "$r" "$1" "$3"
}

# check NAME WANT_CODE METHOD PATH TOKEN [BODY] [WANT_SUBSTRING]
check() {
  local code reply ok=0
  code=$(request "$3" "$4" "$5" "${6:-}")
  reply=$(head -c 200 "$BODY")
  if [ "$code" = "$2" ] && [[ "$reply" == *"${7:-}"* ]]; then ok=1; fi
  result "$1" "$ok" "want $2 got $code  $reply"
}

# --- Starting state ---------------------------------------------------------------
code=$(request GET /api/light "$ADMIN_TOKEN")
if [ "$code" != 200 ]; then
  echo "GET /api/light with the admin token returned $code; is SERVER right?" >&2
  cat "$BODY" >&2; echo >&2
  exit 1
fi
START=$(cat "$BODY")
echo "Server: $SERVER"
echo "Starting state: $START"
if [[ "$START" != *'"state":"off"'* ]] && [ "${SMOKE_FORCE:-0}" != 1 ]; then
  echo "The light is not off; refusing to change it. Set SMOKE_FORCE=1 to run anyway." >&2
  exit 1
fi

# --- Transport ----------------------------------------------------------------------
case "$SERVER" in
  https://*)
    tls=$(curl -s -o /dev/null -w '%{ssl_verify_result}' --max-time 15 "$SERVER/api/light")
    result "TLS certificate verifies" "$([ "$tls" = 0 ] && echo 1 || echo 0)" "ssl_verify_result $tls"
    http="http://${SERVER#https://}"
    redir=$(curl -s -o /dev/null -w '%{http_code} %{redirect_url}' --max-time 15 "$http/api/light")
    result "Plain HTTP redirects to HTTPS" "$([[ "$redir" == 30[178]" https://"* ]] && echo 1 || echo 0)" "$redir"
    root=$(curl -s -o /dev/null -w '%{http_code}' --max-time 15 "$SERVER/")
    result "Proxy hides non-/api paths" "$([ "$root" = 404 ] && echo 1 || echo 0)" "GET / -> $root"
    ;;
  *) echo "SKIP  transport checks (SERVER is not https)" ;;
esac

# --- Auth and errors ----------------------------------------------------------------
big=$(head -c 5000 /dev/zero | tr '\0' a)
check "No token"                      401 GET    /api/light       ""              ""                   '"error"'
check "Wrong token"                   401 GET    /api/light       "wrong-token"   ""                   '"error"'
check "Device token reads light"      200 GET    /api/light       "$DEVICE_TOKEN" ""                   '"state"'
check "Device token cannot PUT"       403 PUT    /api/light       "$DEVICE_TOKEN" '{"state":"red"}'    '"error"'
check "Device token cannot list"      403 GET    /api/completions "$DEVICE_TOKEN" ""                   '"error"'
check "Invalid state"                 400 PUT    /api/light       "$ADMIN_TOKEN"  '{"state":"blue"}'   '"error"'
check "Invalid reminder_id"           400 PUT    /api/light       "$ADMIN_TOKEN"  '{"state":"red","reminder_id":"has space"}' '"error"'
check "Malformed JSON"                400 PUT    /api/light       "$ADMIN_TOKEN"  '{nope'              '"error"'
check "Unknown path"                  404 GET    /api/nope        "$ADMIN_TOKEN"  ""                   '"error"'
check "Unsupported method"            405 DELETE /api/light       "$ADMIN_TOKEN"  ""                   '"error"'
check "Body over 4 KiB"               413 POST   /api/completions "$DEVICE_TOKEN" "{\"reminder_id\":\"$big\",\"source\":\"button\"}" '"error"'

# --- Device flow: red -> button -> green, idempotent completion --------------------
check "Admin sets red ($RID)"         200 PUT    /api/light       "$ADMIN_TOKEN"  "{\"state\":\"red\",\"reminder_id\":\"$RID\"}" '"state":"red"'
check "Device sees red"               200 GET    /api/light       "$DEVICE_TOKEN" ""                   "\"reminder_id\":\"$RID\""
check "Completion recorded"           201 POST   /api/completions "$DEVICE_TOKEN" "{\"reminder_id\":\"$RID\",\"source\":\"button\"}" "\"reminder_id\":\"$RID\""
check "Light turned green"            200 GET    /api/light       "$DEVICE_TOKEN" ""                   '"state":"green"'
check "Duplicate completion is 200"   200 POST   /api/completions "$DEVICE_TOKEN" "{\"reminder_id\":\"$RID\",\"source\":\"button\"}" "\"reminder_id\":\"$RID\""
check "Admin lists completions"       200 GET    "/api/completions?limit=500" "$ADMIN_TOKEN" ""        '"completions"'
n=$(grep -o "\"reminder_id\": *\"$RID\"" "$BODY" | wc -l | tr -d ' ')
result "Completion stored once" "$([ "$n" = 1 ] && echo 1 || echo 0)" "found $n"

# --- Restore ------------------------------------------------------------------------
check "Restore starting state"        200 PUT    /api/light       "$ADMIN_TOKEN"  "$START"             '"state"'

echo "== $pass passed, $fail failed =="
[ "$fail" = 0 ]
