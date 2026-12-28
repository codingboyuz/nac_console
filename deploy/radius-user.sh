#!/usr/bin/env bash
# FreeRADIUS'dagi 802.1X (PEAP-MSCHAPv2) foydalanuvchilarini boshqaradi.
#
#   sudo ./deploy/radius-user.sh add ali          # parolni so'raydi; bo'sh qoldirilsa o'zi yaratadi
#   sudo ./deploy/radius-user.sh del ali
#   sudo ./deploy/radius-user.sh list
set -euo pipefail
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
USERS=${NAC_RADIUS_USERS:-$ROOT/deploy/state/radius/users}
die() { echo "XATO: $*" >&2; exit 1; }

[ -f "$USERS" ] || die "avval sudo ./deploy/install.sh ni ishga tushiring"
[ -w "$USERS" ] || die "sudo bilan ishga tushiring"
CMD=${1:-} LOGIN=${2:-}

edit() {  # fayl joyida yoziladi: egasi va ruxsatlari saqlanadi
  LOGIN=$LOGIN PW=${1:-} python3 - "$USERS" <<'P'
import os, sys
path, login, pw = sys.argv[1], os.environ["LOGIN"], os.environ["PW"]
lines = open(path, encoding="utf-8").read().splitlines()
keep = [line for line in lines if line.split("\t", 1)[0] != login]
if pw:
    keep.append(f'{login}\tCleartext-Password := "{pw}"')
elif len(keep) == len(lines):
    sys.exit(f"XATO: {login} topilmadi")
with open(path, "w", encoding="utf-8") as f:
    f.write("\n".join(keep) + "\n")
P
}
reload() {
  [ -z "${NAC_RADIUS_USERS:-}" ] || return 0
  (cd "$ROOT/backend" && docker compose restart -t 3 freeradius >/dev/null 2>&1) || die "FreeRADIUS qayta ishga tushmadi"
}
check_login() { [[ $LOGIN =~ ^[A-Za-z0-9][A-Za-z0-9._@-]{0,63}$ ]] && [ "$LOGIN" != DEFAULT ] || die "login: harf, raqam va . _ @ - (64 belgigacha)"; }

case $CMD in
  add)
    check_login
    PW=""
    if [ -t 0 ]; then read -rsp "Parol (bo'sh = avtomatik): " PW; echo; else read -r PW || true; fi
    GENERATED=0
    if [ -z "$PW" ]; then PW=$(python3 -c 'import secrets; print(secrets.token_urlsafe(12))'); GENERATED=1; fi
    [ ${#PW} -ge 8 ] || die "parol kamida 8 belgi bo'lsin"
    [[ $PW =~ ^[[:graph:]]+$ && $PW != *[\"\\%]* ]] || die "parolda bo'sh joy, \" \\ va % ishlatilmaydi"
    edit "$PW"; reload
    echo "Tayyor: $LOGIN"
    [ $GENERATED = 0 ] || echo "Parol:  $PW"
    ;;
  del) check_login; edit; reload; echo "O'chirildi: $LOGIN" ;;
  list) sed -n 's/\tCleartext-Password.*//p' "$USERS" | sort ;;
  *) sed -n '2,6p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
