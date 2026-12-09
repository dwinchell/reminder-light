#!/usr/bin/env bash
# Smoke test of a running reminder-light server against docs/api-v2.md and docs/openapi.yaml.
#
# Usage:
#   SERVER=https://light.example.com bash server/smoke_test.sh
#
# SERVER is the bare origin (no /api, no trailing slash).
# Secrets come from ADMIN_TOKEN, ENROLLMENT_TOKEN and APP_PASSWORD if set; otherwise they
# are read from AWS SSM (/reminder-light/admin-token, /reminder-light/enrollment-token,
# /reminder-light/app-password, region AWS_REGION, default us-east-1). They are never
# printed.
#
# Side effects on the server, all cleaned up except the events:
#   - a reminder named "smoke-<epoch>" (UTC window starting at the next minute) is
#     created, fires, is confirmed as device "smoke", then deleted. Its activation and
#     confirmation events stay in the event log.
#   - a test light rl-000000000000 is paired, then deleted.
#   - an app named "smoke" logs in, then logs out. One wrong password is sent first.
# The firing check waits for the next minute boundary (up to about 90 s).
# The script refuses to run unless GET /api/status is "waiting", because confirming
# confirms every firing reminder (set SMOKE_FORCE=1 to override).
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
if [ -z "${ADMIN_TOKEN:-}" ]; then
  ADMIN_TOKEN=$(ssm_get /reminder-light/admin-token) || { echo "cannot read admin token from SSM; set ADMIN_TOKEN" >&2; exit 1; }
fi
if [ -z "${ENROLLMENT_TOKEN:-}" ]; then
  ENROLLMENT_TOKEN=$(ssm_get /reminder-light/enrollment-token) || { echo "cannot read enrollment token from SSM; set ENROLLMENT_TOKEN" >&2; exit 1; }
fi
if [ -z "${APP_PASSWORD:-}" ]; then
  APP_PASSWORD=$(ssm_get /reminder-light/app-password) || { echo "cannot read app password from SSM; set APP_PASSWORD" >&2; exit 1; }
fi

BODY=$(mktemp)
trap 'rm -f "$BODY"' EXIT
NAME="smoke-$(date +%s)"
LIGHT=rl-000000000000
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
# The reply is printed unless it may hold a secret (SECRET=1 in the environment).
check() {
  local code reply ok=0
  code=$(request "$3" "$4" "$5" "${6:-}")
  reply=$(head -c 200 "$BODY")
  if [ "$code" = "$2" ] && [[ "$reply" == *"${7:-}"* ]]; then ok=1; fi
  [ "${SECRET:-0}" = 1 ] && reply="(reply hidden)"
  result "$1" "$ok" "want $2 got $code  $reply"
}

# field NAME -> value of a flat string field in $BODY
field() {
  grep -o "\"$1\":\"[^\"]*\"" "$BODY" | head -n 1 | cut -d'"' -f4
}

# --- Starting state ---------------------------------------------------------------
code=$(request GET /api/status "$ADMIN_TOKEN")
if [ "$code" != 200 ]; then
  echo "GET /api/status with the admin token returned $code; is SERVER right?" >&2
  cat "$BODY" >&2; echo >&2
  exit 1
fi
START=$(cat "$BODY")
echo "Server: $SERVER"
echo "Starting status: $START"
if [[ "$START" != '{"status":"waiting"}' ]] && [ "${SMOKE_FORCE:-0}" != 1 ]; then
  echo "Status is not waiting; confirming would confirm real reminders. Set SMOKE_FORCE=1 to run anyway." >&2
  exit 1
fi

# --- Transport ----------------------------------------------------------------------
case "$SERVER" in
  https://*)
    tls=$(curl -s -o /dev/null -w '%{ssl_verify_result}' --max-time 15 "$SERVER/api/status")
    result "TLS certificate verifies" "$([ "$tls" = 0 ] && echo 1 || echo 0)" "ssl_verify_result $tls"
    http="http://${SERVER#https://}"
    redir=$(curl -s -o /dev/null -w '%{http_code} %{redirect_url}' --max-time 15 "$http/api/status")
    result "Plain HTTP redirects to HTTPS" "$([[ "$redir" == 30[178]" https://"* ]] && echo 1 || echo 0)" "$redir"
    root=$(curl -s -o /dev/null -w '%{http_code}' --max-time 15 "$SERVER/")
    result "Proxy hides non-/api paths" "$([ "$root" = 404 ] && echo 1 || echo 0)" "GET / -> $root"
    ;;
  *) echo "SKIP  transport checks (SERVER is not https)" ;;
esac

# --- Auth and errors ----------------------------------------------------------------
big=$(head -c 5000 /dev/zero | tr '\0' a)
check "No token"                      401 GET    /api/status      ""                   ""  '"error"'
check "Wrong token"                   401 GET    /api/status      "wrong-token"        ""  '"error"'
check "Enrollment token cannot read"  403 GET    /api/status      "$ENROLLMENT_TOKEN"  ""  '"error"'
check "Admin token cannot claim"      403 POST   /api/devices/claims "$ADMIN_TOKEN"    "{\"device_id\":\"$LIGHT\"}" '"error"'
check "Times must differ"             400 POST   /api/reminders   "$ADMIN_TOKEN"       '{"name":"x","begin_time":"07:00","end_time":"07:00"}' '"error"'
check "Unknown field"                 400 POST   /api/reminders   "$ADMIN_TOKEN"       '{"name":"x","begin_time":"07:00","end_time":"08:00","color":"red"}' '"error"'
check "Malformed JSON"                400 POST   /api/reminders   "$ADMIN_TOKEN"       '{nope' '"error"'
check "Bad event filter"              400 GET    "/api/events?type=fired" "$ADMIN_TOKEN" "" '"error"'
check "Unknown reminder"              404 GET    /api/reminders/rem-00000000 "$ADMIN_TOKEN" "" '"error"'
check "Unknown path"                  404 GET    /api/nope        "$ADMIN_TOKEN"       ""  '"error"'
check "Old API is gone"               404 GET    /api/light       "$ADMIN_TOKEN"       ""  '"error"'
check "Unsupported method"            405 DELETE /api/status      "$ADMIN_TOKEN"       ""  '"error"'
check "Body over 4 KiB"               413 POST   /api/reminders   "$ADMIN_TOKEN"       "{\"name\":\"$big\"}" '"error"'

# --- App login ----------------------------------------------------------------------
check "Wrong password"                401 POST   /api/sessions    ""                   '{"password":"wrong-password","name":"smoke"}' '"error"'
SECRET=1 check "App logs in"          201 POST   /api/sessions    ""                   "{\"password\":\"$APP_PASSWORD\",\"name\":\"smoke\"}" '"token":"'
APP_ID=$(field device_id)
APP_TOKEN=$(field token)
check "App lists devices"             200 GET    /api/devices     "$APP_TOKEN"         ""  "\"id\":\"$APP_ID\""

# --- Pairing a light ----------------------------------------------------------------
check "Light claims (pending)"        202 POST   /api/devices/claims "$ENROLLMENT_TOKEN" "{\"device_id\":\"$LIGHT\"}" '{"status":"pending"}'
check "App approves light"            200 POST   "/api/devices/$LIGHT/approve" "$APP_TOKEN" '{"name":"smoke light"}' '"status":"approved"'
SECRET=1 check "Light gets its token" 200 POST   /api/devices/claims "$ENROLLMENT_TOKEN" "{\"device_id\":\"$LIGHT\"}" '"status":"approved"'
LIGHT_TOKEN=$(field token)
check "Token is delivered once"       409 POST   /api/devices/claims "$ENROLLMENT_TOKEN" "{\"device_id\":\"$LIGHT\"}" '"error"'
check "Light reads status"            200 GET    /api/status      "$LIGHT_TOKEN"       ""  '"status":"'
check "Light cannot list events"      403 GET    /api/events      "$LIGHT_TOKEN"       ""  '"error"'
check "Light confirms only as itself" 403 POST   /api/confirmations "$LIGHT_TOKEN"     '{"device_id":"smoke"}' '"error"'

# --- Reminder fires and is confirmed ------------------------------------------------
# Window: the next UTC minute (or the one after, if the next is under 20 s away), 2 min.
now=$(date -u +%s)
begin=$(( (now / 60 + 1) * 60 ))
[ $((begin - now)) -lt 20 ] && begin=$((begin + 60))
fmt() { date -u -d "@$1" +%H:%M 2>/dev/null || date -u -r "$1" +%H:%M; }
B=$(fmt "$begin"); E=$(fmt $((begin + 120)))
check "Create reminder ($B-$E UTC)"   201 POST   /api/reminders   "$ADMIN_TOKEN"       "{\"name\":\"$NAME\",\"begin_time\":\"$B\",\"end_time\":\"$E\",\"timezone\":\"UTC\"}" '"state":"waiting"'
RID=$(field id)
echo "      waiting for $B UTC ..."
sleep $((begin - $(date -u +%s) + 1))
check "Status is firing"              200 GET    /api/status      "$LIGHT_TOKEN"       ""  '{"status":"firing"}'
check "Reminder is firing and active" 200 GET    "/api/reminders/$RID" "$LIGHT_TOKEN"  ""  '"active":true,"state":"firing"'
check "Light confirms"                200 POST   /api/confirmations "$LIGHT_TOKEN"     "{\"device_id\":\"$LIGHT\"}" '{"confirmed":1}'
check "Status is confirmed"           200 GET    /api/status      "$APP_TOKEN"         ""  '{"status":"confirmed"}'
check "Repeat confirm is safe"        200 POST   /api/confirmations "$ADMIN_TOKEN"     '{"device_id":"smoke"}' '{"confirmed":0}'
check "Events recorded"               200 GET    "/api/events?reminder_id=$RID" "$ADMIN_TOKEN" "" "\"type\":\"confirmation\",\"occurred_at\":\""
n=$(grep -o '"type":"[a-z]*"' "$BODY" | tr '\n' ' ')
result "Activation then confirmation" "$([ "$n" = '"type":"confirmation" "type":"activation" ' ] && echo 1 || echo 0)" "$n"

# --- Clean up -----------------------------------------------------------------------
check "Delete reminder"               204 DELETE "/api/reminders/$RID" "$ADMIN_TOKEN"  ""
check "Delete light"                  204 DELETE "/api/devices/$LIGHT" "$APP_TOKEN"    ""
check "Deleted light's token fails"   401 GET    /api/status      "$LIGHT_TOKEN"       ""  '"error"'
check "App logs out"                  204 DELETE "/api/devices/$APP_ID" "$APP_TOKEN"   ""
check "Status back to waiting"        200 GET    /api/status      "$ADMIN_TOKEN"       ""  '{"status":"waiting"}'

echo "== $pass passed, $fail failed =="
[ "$fail" = 0 ]
