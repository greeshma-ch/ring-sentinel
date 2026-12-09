#!/usr/bin/env bash
# Starts `stripe listen` and copies THIS session's signing secret into api/.env.
# After it prints ">>> secret updated", restart puma.
ENVFILE="$(cd "$(dirname "$0")/.." && pwd)/api/.env"
LOG=/tmp/stripe_listen.log
pkill -f "stripe listen" 2>/dev/null; sleep 1
: > "$LOG"
(
  for _ in $(seq 1 60); do
    SEC=$(grep -o 'whsec_[A-Za-z0-9]*' "$LOG" | head -1)
    if [ -n "$SEC" ]; then
      [ -n "$(tail -c1 "$ENVFILE")" ] && echo >> "$ENVFILE"
      sed -i '/^STRIPE_WEBHOOK_SECRET=/d' "$ENVFILE"
      printf 'STRIPE_WEBHOOK_SECRET=%s\n' "$SEC" >> "$ENVFILE"
      echo ">>> secret updated in api/.env (ends ${SEC: -4}). Restart puma now." >&2
      break
    fi
    sleep 1
  done
) &
stripe listen \
  --events customer.created,payment_intent.created,payment_intent.succeeded,payment_intent.payment_failed,charge.succeeded,charge.failed,charge.refunded,charge.dispute.created,radar.early_fraud_warning.created \
  --forward-to localhost:4567/webhooks/stripe 2>&1 | tee "$LOG"
