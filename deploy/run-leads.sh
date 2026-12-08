#!/usr/bin/env bash
# Ручний запуск (від root): bash /opt/instagram-report/deploy/run-leads.sh buro test|send
#   test — показати нові ліди в терміналі, у групу не слати і не запам'ятовувати
#   send — надіслати нові ліди в групу зараз (як за розкладом)
set -euo pipefail
NAME=${1:?вкажіть назву, напр. buro}; MODE=${2:-test}
case "$MODE" in test) M=test;; send) M=scheduled;; *) echo "режим: test або send"; exit 1;; esac
ENV=/etc/instagram-report/leads-$NAME.env
[ -f "$ENV" ] || { echo "немає файлу $ENV"; exit 1; }
exec runuser -u igreport -- bash -c "set -a; . '$ENV'; set +a; cd /opt/instagram-report && exec .venv/bin/python -m leads.main --mode $M"
