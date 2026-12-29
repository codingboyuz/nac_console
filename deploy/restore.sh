#!/usr/bin/env bash
# backup.sh olgan zaxirani tiklaydi: shu serverda yoki kod yuklangan yangi serverda.
#
#   sudo ./deploy/restore.sh FAYL [--ip SERVER_IP] [--subnets ...] --yes
#
# DIQQAT: bu serverdagi hozirgi baza va sozlamalar zaxiradagisi bilan almashadi.
set -euo pipefail
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
die() { echo "XATO: $*" >&2; exit 1; }
FILE=${1:-}; [ -n "$FILE" ] || { sed -n '2,6p' "$0" | sed 's/^# \{0,1\}//'; exit 1; }
shift
YES=0 ARGS=()
while [ $# -gt 0 ]; do
  case $1 in
    --yes) YES=1; shift ;;
    --ip|--subnets) [ $# -ge 2 ] || die "$1 uchun qiymat kerak"; ARGS+=("$1" "$2"); shift 2 ;;
    *) die "noma'lum parametr: $1" ;;
  esac
done
[ "$(id -u)" = 0 ] || die "sudo bilan ishga tushiring"
[ -f "$FILE" ] || die "fayl topilmadi: $FILE"
command -v docker >/dev/null || die "avval Docker kerak: sudo ./deploy/install.sh --ip SERVER_IP (keyin shu buyruqni qaytaring)"
umask 077
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
tar xf "$FILE" -C "$T" --no-same-owner nac.dump env state version || die "zaxira fayli buzilgan"
[ -s "$T/nac.dump" ] && grep -q '^CREDENTIAL_KEYS=.' "$T/env" || die "zaxira to'liq emas"
echo "Zaxira versiyasi: $(cat "$T/version")"
if [ $YES = 0 ]; then
  echo "Bu serverdagi hozirgi ma'lumot zaxiradagisi bilan almashadi. Rozi bo'lsangiz, oxiriga --yes qo'shib qaytaring."
  exit 1
fi
if [ -f "$ROOT/backend/.env" ]; then
  OLD=$ROOT/deploy/state-before-restore-$(date +%Y%m%d-%H%M%S)
  mkdir "$OLD"; cp "$ROOT/backend/.env" "$OLD/env"
  [ ! -d "$ROOT/deploy/state" ] || mv "$ROOT/deploy/state" "$OLD/state"
  echo "Eski sozlamalar: $OLD"
fi
cp "$T/env" "$ROOT/backend/.env"
cp -a "$T/state" "$ROOT/deploy/state"
cd "$ROOT/backend"
docker compose stop backend worker beat >/dev/null 2>&1 || true
docker compose up -d --no-deps postgres >/dev/null 2>&1 || die "baza ishga tushmadi"
for i in $(seq 40); do
  docker compose exec -T postgres pg_isready -q -U nac -d nac && break
  [ "$i" -lt 40 ] || die "baza tayyor bo'lmadi"
  sleep 2
done
# Bu serverda baza boshqa parol bilan yaratilgan bo'lishi mumkin: .env dagisi qo'yiladi.
{ printf "\\\\set pw '%s'\n" "$(sed -n 's/^POSTGRES_PASSWORD=//p' .env | tail -1)"
  echo "ALTER USER nac PASSWORD :'pw';"
  echo 'DROP SCHEMA public CASCADE; CREATE SCHEMA public;'
} | docker compose exec -T postgres psql -q -v ON_ERROR_STOP=1 -U nac -d nac >/dev/null 2>&1 || die "baza tozalanmadi"
docker compose exec -T postgres pg_restore -U nac -d nac --no-owner --exit-on-error < "$T/nac.dump" || die "baza tiklanmadi"
echo "Baza tiklandi"
cd "$ROOT"
exec "$ROOT/deploy/install.sh" "${ARGS[@]}"
