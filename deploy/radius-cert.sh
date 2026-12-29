#!/usr/bin/env bash
# 802.1X uchun shaxsiy sertifikatlar (EAP-TLS): parolsiz, qurilmaga o'rnatiladigan .p12 fayl.
#
#   sudo ./deploy/radius-cert.sh add ali-laptop [KUN]   # .p12 yaratadi, parolini ko'rsatadi (365 kun)
#   sudo ./deploy/radius-cert.sh revoke ali-laptop      # yo'qolgan qurilma: tarmoqqa boshqa kirmaydi
#   sudo ./deploy/radius-cert.sh list
set -euo pipefail
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
RADIUS=${NAC_RADIUS_DIR:-$ROOT/deploy/state/radius}
CA=$RADIUS/ca-private CERTS=$RADIUS/certs OUT=$RADIUS/clients
die() { echo "XATO: $*" >&2; exit 1; }
[ -d "$RADIUS" ] || die "avval sudo ./deploy/install.sh ni ishga tushiring"
[ -r "$CA/ca.key" ] || die "sudo bilan ishga tushiring"
umask 077
CMD=${1:-} NAME=${2:-}

prepare() {
  mkdir -p "$OUT" "$CA/issued"
  [ -f "$CA/index.txt" ] || : > "$CA/index.txt"
  [ -f "$CA/crlnumber" ] || echo 1000 > "$CA/crlnumber"
  cat > "$CA/ca.cnf" <<X
[ca]
default_ca = nac
[nac]
database = $CA/index.txt
new_certs_dir = $CA/issued
certificate = $CERTS/ca.pem
private_key = $CA/ca.key
crlnumber = $CA/crlnumber
default_md = sha256
default_crl_days = 3650
rand_serial = yes
unique_subject = no
policy = any
x509_extensions = client
[any]
organizationName = optional
commonName = supplied
[client]
basicConstraints = critical,CA:FALSE
keyUsage = critical,digitalSignature
extendedKeyUsage = clientAuth
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid
[req]
distinguished_name = dn
prompt = no
[dn]
X
}
ca() { openssl ca -config "$CA/ca.cnf" -batch "$@" 2>"$CA/last.log" || { tail -3 "$CA/last.log" >&2; die "openssl ca"; }; }
publish_crl() {  # FreeRADIUS CA bilan bekor qilinganlar ro'yxatini bitta fayldan o'qiydi
  ca -gencrl -out "$CA/crl.pem"
  cat "$CERTS/ca.pem" "$CA/crl.pem" > "$CERTS/ca-crl.pem"
  chown --reference="$CERTS/ca.pem" "$CERTS/ca-crl.pem"
  chmod 640 "$CERTS/ca-crl.pem"
}
reload() {
  [ -z "${NAC_RADIUS_DIR:-}" ] || return 0
  (cd "$ROOT/backend" && docker compose restart -t 3 freeradius >/dev/null 2>&1) || die "FreeRADIUS qayta ishga tushmadi"
}
check_name() { [[ $NAME =~ ^[A-Za-z0-9][A-Za-z0-9._@-]{0,63}$ ]] || die "nom: harf, raqam va . _ @ - (64 belgigacha)"; }
valid() {  # NOM: amaldagi sertifikatlarining seriya raqamlari
  awk -F'\t' -v cn="/CN=$1" '$1 == "V" && substr($6, length($6) - length(cn) + 1) == cn {print $4}' "$CA/index.txt"
}

case $CMD in
  init) prepare; publish_crl ;;  # install.sh chaqiradi
  add)
    check_name; prepare
    DAYS=${3:-365}
    [[ $DAYS =~ ^[0-9]{1,4}$ ]] && [ "$DAYS" -ge 1 ] && [ "$DAYS" -le 1825 ] || die "kun: 1 dan 1825 gacha"
    [ -z "$(valid "$NAME")" ] || die "$NAME uchun sertifikat bor. Avval: revoke $NAME"
    PW=$(python3 -c 'import secrets; print(secrets.token_urlsafe(9))')
    T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
    openssl req -config "$CA/ca.cnf" -newkey rsa:2048 -nodes -keyout "$T/key" -out "$T/csr" \
      -subj "/O=NAC Console/CN=$NAME" 2>/dev/null
    ca -in "$T/csr" -out "$T/crt" -notext -days "$DAYS"
    PW=$PW openssl pkcs12 -export -inkey "$T/key" -in "$T/crt" -certfile "$CERTS/ca.pem" \
      -name "$NAME" -passout env:PW -out "$OUT/$NAME.p12"
    echo "Fayl:   $OUT/$NAME.p12"
    echo "Parol:  $PW"
    echo "Faylni qurilmaga ko'chirib o'rnating, keyin serverdan o'chiring."
    ;;
  revoke)
    check_name; prepare
    SERIALS=$(valid "$NAME")
    [ -n "$SERIALS" ] || die "$NAME uchun amaldagi sertifikat topilmadi"
    for s in $SERIALS; do ca -revoke "$CA/issued/$s.pem"; done
    rm -f "$OUT/$NAME.p12"
    publish_crl; reload
    echo "Bekor qilindi: $NAME. Hozir ulangan bo'lsa, panelda Sessiyalar bo'limidan uzing."
    ;;
  list)
    prepare
    awk -F'\t' '{split($6, n, "/CN="); s = $1 == "V" ? "amalda" : ($1 == "R" ? "bekor" : "tugagan");
      e = substr($2, length($2) - 12, 6); printf "%-30s %-8s 20%s-%s-%s gacha\n", n[2], s, substr(e,1,2), substr(e,3,2), substr(e,5,2)}' "$CA/index.txt"
    ;;
  *) sed -n '2,6p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
