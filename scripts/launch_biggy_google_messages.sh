#!/bin/zsh

# Keep Google Messages in Biggy's isolated Chrome profile and make the
# controlled page explicit. macOS can otherwise hand the launch request to an
# unrelated Chrome session, leaving the PA status probe with an empty CDP port.
/usr/bin/open -W -n -a "Google Chrome" --args \
  --user-data-dir=/Users/rick/.hermes/profiles/biggy/google-messages-cockpit \
  --remote-debugging-address=127.0.0.1 \
  --remote-debugging-port=9223 \
  --no-first-run \
  --no-default-browser-check \
  about:blank &
chrome_wait_pid=$!

for _attempt in {1..40}; do
  if /usr/bin/curl -fsS --max-time 1 http://127.0.0.1:9223/json/version >/dev/null 2>&1; then
    /usr/bin/curl -fsS -X PUT --max-time 3 \
      'http://127.0.0.1:9223/json/new?https%3A%2F%2Fmessages.google.com%2Fweb%2F' \
      >/dev/null 2>&1 || true
    break
  fi
  /bin/sleep 0.25
done

wait "$chrome_wait_pid"
