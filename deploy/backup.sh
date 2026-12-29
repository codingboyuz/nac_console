#!/usr/bin/env bash
# Butun dasturning zaxirasi: baza, kalitlar (.env), RADIUS sertifikatlari va foydalanuvchilari.
#
#   sudo ./deploy/backup.sh [--dir PAPKA] [--keep SONI] [--to user@server:/papka]
#   sudo ./deploy/backup.sh --every 15min [--to ...]     # systemd taymeri: o'zi takrorlaydi
#   sudo ./deploy/backup.sh --every off
#
# Tiklash (shu yoki boshqa serverda): sudo ./deploy/restore.sh FAYL
set -euo pipefail
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
DIR=/var/backups/nac-console KEEP=14 TO="" EVERY=""
die() { echo "XATO: $*" >&2; exit 1; }
while [ $# -gt 0 ]; do
  case $1 in
    --dir|--keep|--to|--every) [ $# -ge 2 ] || die "$1 uchun qiymat kerak" ;;
    *) sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
  esac
  case $1 in
    --dir) DIR=$2 ;;
    --keep) KEEP=$2 ;;
    --to) TO=$2 ;;
    --every) EVERY=$2 ;;
  esac
  shift 2
done
[ "$(id -u)" = 0 ] || die "sudo bilan ishga tushiring"
[[ $KEEP =~ ^[1-9][0-9]{0,3}$ ]] || die "--keep: 1 dan katta son"
[[ $DIR =~ ^/[A-Za-z0-9._/-]+$ ]] || die "--dir: to'liq yo'l, bo'sh joysiz"
[ -z "$TO" ] || [[ $TO =~ ^[A-Za-z0-9._-]+@[A-Za-z0-9._-]+:/[A-Za-z0-9._/-]+$ ]] || die "--to: user@server:/papka"

if [ -n "$EVERY" ]; then
  UNIT=/etc/systemd/system/nac-console-backup
  if [ "$EVERY" = off ]; then
    systemctl disable --now nac-console-backup.timer >/dev/null 2>&1 || true
    rm -f "$UNIT.service" "$UNIT.timer"; systemctl daemon-reload
    echo "Avtomatik zaxira o'chirildi"; exit 0
  fi
  [[ $EVERY =~ ^[1-9][0-9]*(min|h|d)$ ]] || die "--every: masalan 15min, 1h, 1d yoki off"
  printf '[Unit]\nDescription=NAC Console backup\nAfter=docker.service\n[Service]\nType=oneshot\nExecStart=%s/deploy/backup.sh --dir %s --keep %s%s\n' \
    "$ROOT" "$DIR" "$KEEP" "${TO:+ --to $TO}" > "$UNIT.service"
  printf '[Unit]\nDescription=NAC Console backup\n[Timer]\nOnBootSec=5min\nOnUnitActiveSec=%s\n[Install]\nWantedBy=timers.target\n' "$EVERY" > "$UNIT.timer"
  systemctl daemon-reload
  systemctl enable --now nac-console-backup.timer >/dev/null 2>&1 || die "taymer yoqilmadi"
  systemctl start nac-console-backup.service || die "birinchi zaxira olinmadi: journalctl -u nac-console-backup"
  echo "Har $EVERY da zaxira olinadi: $DIR"; exit 0
fi

umask 077
mkdir -p "$DIR"
T=$(mktemp -d "$DIR/.tmp.XXXXXX"); trap 'rm -rf "$T"' EXIT
(cd "$ROOT/backend" && docker compose exec -T postgres pg_dump -U nac -Fc nac) > "$T/nac.dump" || die "bazadan nusxa olinmadi"
[ -s "$T/nac.dump" ] || die "baza nusxasi bo'sh"
cp "$ROOT/backend/.env" "$T/env"
cp -a "$ROOT/deploy/state" "$T/state"
git -C "$ROOT" rev-parse HEAD > "$T/version" 2>/dev/null || echo unknown > "$T/version"
FILE=$DIR/nac-$(date +%Y%m%d-%H%M%S).tar
tar cf "$FILE.part" -C "$T" nac.dump env state version
mv "$FILE.part" "$FILE"
find "$DIR" -maxdepth 1 -name 'nac-*.tar' -printf '%f\n' | sort -r | tail -n "+$((KEEP + 1))" | while read -r old; do rm -f "$DIR/$old"; done
echo "Zaxira: $FILE ($(du -h "$FILE" | cut -f1))"
if [ -n "$TO" ]; then
  # Fayl to'liq yetib borgandan keyingina o'z nomini oladi.
  HOST=${TO%%:*} DEST=${TO#*:} NAME=$(basename "$FILE")
  SSH=(-o BatchMode=yes -o ConnectTimeout=15)
  ssh "${SSH[@]}" "$HOST" "umask 077; mkdir -p '$DEST'" || die "$HOST ga ulanib bo'lmadi: root'ning SSH kaliti u yerda bormi?"
  scp -q "${SSH[@]}" "$FILE" "$HOST:$DEST/$NAME.part"
  ssh "${SSH[@]}" "$HOST" "mv '$DEST/$NAME.part' '$DEST/$NAME'; ls -1 '$DEST'/nac-*.tar | sort -r | tail -n +$((KEEP + 1)) | xargs -r rm -f"
  echo "Nusxa: $TO/$NAME"
fi
