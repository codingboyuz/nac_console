#!/usr/bin/env bash
# NAC Console + FreeRADIUS'ni Ubuntu/Debian serverga o'rnatadi yoki yangilaydi.
#
#   sudo ./deploy/install.sh                       # hammasi avtomatik
#   sudo ./deploy/install.sh --ip 192.0.2.10 --subnets 192.0.2.0/24,198.51.100.0/24
#
# Qayta ishga tushirish xavfsiz: mavjud parol, kalit, sertifikat va foydalanuvchilar saqlanadi.
set -euo pipefail
umask 022

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
ENV_FILE=$ROOT/backend/.env
STATE=$ROOT/deploy/state
RADIUS=$STATE/radius
DOCKER_NET=172.28.0.0/24
RADIUS_GID=101   # freeradius-server image'idagi "freerad" guruhi
IP="" SUBNETS="" GUEST_VLAN="" QUARANTINE_VLAN="" HTTP_PORT="" PREPARE_ONLY=0

say()  { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
ok()   { printf '    \033[32mOK\033[0m  %s\n' "$*"; }
warn() { printf '    \033[33mDIQQAT\033[0m  %s\n' "$*" >&2; }
die()  { printf '\n\033[31mXATO:\033[0m %s\n' "$*" >&2; exit 1; }

usage() {
  cat <<'U'
Ishlatish: sudo ./deploy/install.sh [parametrlar]
  --ip IP                 serverning switch'lar ko'radigan IP manzili (odatda o'zi topadi)
  --subnets CIDR[,CIDR]   switch'lar boshqaruv tarmoqlari (odatda server tarmog'i)
  --guest-vlan N          mehmon VLAN (standart 20)
  --quarantine-vlan N     karantin VLAN (standart 999)
  --http-port N           panel porti (standart 80)
  --prepare-only          faqat sozlama fayllarini yaratadi, hech narsa o'rnatmaydi
Parametrlar backend/.env ga yoziladi; keyingi safar berilmasa, o'sha qiymat qoladi.
U
}

while [ $# -gt 0 ]; do
  case $1 in
    -h|--help) usage; exit 0 ;;
    --prepare-only) PREPARE_ONLY=1; shift; continue ;;
    --ip|--subnets|--guest-vlan|--quarantine-vlan|--http-port)
      [ $# -ge 2 ] || die "$1 uchun qiymat kerak" ;;
    *) usage; die "noma'lum parametr: $1" ;;
  esac
  case $1 in
    --ip) IP=$2 ;;
    --subnets) SUBNETS=$2 ;;
    --guest-vlan) GUEST_VLAN=$2 ;;
    --quarantine-vlan) QUARANTINE_VLAN=$2 ;;
    --http-port) HTTP_PORT=$2 ;;
  esac
  shift 2
done

compose() { (cd "$ROOT/backend" && docker compose "$@"); }
env_get() { [ -f "$ENV_FILE" ] && sed -n "s/^$1=//p" "$ENV_FILE" | tail -1 || true; }
env_set() {  # KEY VALUE: qatorni almashtiradi yoki qo'shadi (qiymat buyruq qatoriga chiqmaydi)
  KEY=$1 VALUE=$2 python3 - "$ENV_FILE" <<'P'
import os, sys
path, key, value = sys.argv[1], os.environ["KEY"], os.environ["VALUE"]
lines = open(path, encoding="utf-8").read().splitlines()
new = f"{key}={value}"
hits = [i for i, line in enumerate(lines) if line.startswith(key + "=")]
if hits:
    lines[hits[-1]] = new
else:
    lines.append(new)
with open(path, "w", encoding="utf-8") as f:
    f.write("\n".join(lines) + "\n")
P
}
env_default() { [ -n "$(env_get "$1")" ] || env_set "$1" "$2"; }
clean_env() {  # .env.example'dan qolgan <...> qiymatlarni olib tashlaydi: env_default haqiqiysini yozadi
  local keep=""
  # Baza shu parol bilan yaratilgan bo'lsa, uni almashtirish bazaga ulanishni buzadi.
  if docker volume inspect huawei-nac_pgdata >/dev/null 2>&1; then keep=POSTGRES_PASSWORD; fi
  KEEP=$keep python3 - "$ENV_FILE" <<'P'
import os, re, sys
path = sys.argv[1]
lines = open(path, encoding="utf-8").read().splitlines()
bad = {m[1] for m in (re.match(r"(\w+)=.*<[A-Z0-9_]+>", line) for line in lines) if m}
bad.discard(os.environ["KEEP"])
if bad:
    if "JWT_SECRET" in bad:
        bad.add("ENVIRONMENT")  # to'ldirilmagan shablon: undagi "dev" ham server uchun emas
    with open(path, "w", encoding="utf-8") as f:
        f.write("".join(line + "\n" for line in lines if line.split("=", 1)[0] not in bad))
    print("    to'ldirilmagan qiymatlar qaytadan yaratiladi:", ", ".join(sorted(bad)))
P
}
token() { python3 -c 'import secrets; print(secrets.token_urlsafe(48))'; }

check_system() {
  say "1/6  Tizimni tekshirish"
  [ "$(id -u)" = 0 ] || die "sudo bilan ishga tushiring: sudo $0"
  # shellcheck disable=SC1091
  . /etc/os-release
  case " ${ID:-} ${ID_LIKE:-} " in *debian*|*ubuntu*) ok "$PRETTY_NAME" ;; *) die "Ubuntu yoki Debian kerak (topildi: ${PRETTY_NAME:-?})" ;; esac
  local ram disk
  ram=$(awk '/^(MemTotal|SwapTotal)/{s+=$2} END{print int(s/1024)}' /proc/meminfo)
  disk=$(df -Pm "$ROOT" | awk 'NR==2{print $4}')
  [ "$ram" -ge 2500 ] || warn "RAM + swap ${ram} MB: panelni yig'ish uchun kamida 2500 MB tavsiya etiladi"
  if [ ! -f "$ENV_FILE" ] && [ "$disk" -lt 8000 ]; then die "diskda ${disk} MB bo'sh, kamida 8000 MB kerak"; fi
  ok "RAM+swap ${ram} MB, diskda ${disk} MB bo'sh"
}

install_packages() {
  say "2/6  Kerakli dasturlar (Docker, OpenSSL, Python)"
  local need=()
  command -v openssl >/dev/null || need+=(openssl)
  command -v curl >/dev/null || need+=(curl)
  command -v python3 >/dev/null || need+=(python3)
  command -v docker >/dev/null || need+=(docker.io)
  docker compose version >/dev/null 2>&1 || need+=(docker-compose-v2)
  docker buildx version >/dev/null 2>&1 || need+=(docker-buildx)
  if [ ${#need[@]} -gt 0 ]; then
    apt-get update -qq
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "${need[@]}" >/dev/null ||
      die "paketlar o'rnatilmadi: ${need[*]}"
  fi
  systemctl enable --now docker >/dev/null 2>&1 || true
  docker info >/dev/null 2>&1 || die "Docker ishlamayapti: systemctl status docker"
  local v; v=$(docker compose version --short | tr -d v)
  [ "$(printf '%s\n2.24.4\n' "$v" | sort -V | head -1)" = 2.24.4 ] || die "Docker Compose 2.24.4+ kerak (topildi: $v)"
  ok "$(docker --version), compose $v"
}

write_env() {
  say "3/6  Sozlamalar (backend/.env)"
  if [ ! -f "$ENV_FILE" ]; then
    (umask 077; printf '# deploy/install.sh yaratgan. Maxfiy kalitlar bor: hech kimga bermang.\n' > "$ENV_FILE")
    ok "yangi .env yaratildi"
  else
    ok "mavjud .env saqlanadi"
  fi
  chmod 600 "$ENV_FILE"
  clean_env
  [ -n "$IP" ] || IP=$(env_get CONTROLLER_IPS | cut -d, -f1)
  [ -n "$IP" ] || IP=$(ip -4 route get 1.1.1.1 2>/dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p' | head -1)
  [ -n "$IP" ] || die "server IP manzili topilmadi: --ip bilan bering"
  [ -n "$SUBNETS" ] || SUBNETS=$(env_get RADIUS_CLIENT_SUBNETS)
  [ -n "$SUBNETS" ] || SUBNETS=$(ip -o -4 addr show 2>/dev/null | awk -v ip="$IP" 'index($4, ip "/")==1{print $4; exit}')
  [ -n "$SUBNETS" ] || die "switch'lar tarmog'i topilmadi: --subnets bilan bering"
  SUBNETS=$(python3 - "$IP" "$SUBNETS" "$DOCKER_NET" <<'P'
import ipaddress, sys
try:
    ipaddress.IPv4Address(sys.argv[1])
    nets = [ipaddress.IPv4Network(s.strip(), strict=False) for s in sys.argv[2].split(",")]
except ValueError as exc:
    sys.exit(f"noto'g'ri manzil: {exc}")
docker = ipaddress.IPv4Network(sys.argv[3])
for net in nets:
    if net.prefixlen == 0:
        sys.exit("0.0.0.0/0 ga ruxsat berilmaydi: aniq tarmoqni yozing")
    if net.overlaps(docker):
        sys.exit(f"{net} Docker ichki tarmog'i {docker} bilan ustma-ust tushadi")
print(",".join(dict.fromkeys(map(str, nets))))
P
  ) || die "--ip yoki --subnets qiymatini tekshiring"
  local v
  for v in "$GUEST_VLAN" "$QUARANTINE_VLAN"; do
    [ -z "$v" ] || { [[ $v =~ ^[0-9]+$ ]] && [ "$v" -ge 1 ] && [ "$v" -le 4094 ]; } || die "VLAN 1-4094 bo'lishi kerak: $v"
  done
  [ -z "$HTTP_PORT" ] || [[ $HTTP_PORT =~ ^[0-9]+$ ]] || die "port noto'g'ri: $HTTP_PORT"

  env_set COMPOSE_FILE "docker-compose.yml:../deploy/docker-compose.server.yml:../deploy/docker-compose.radius.yml"
  env_default ENVIRONMENT prod
  env_default LOG_LEVEL INFO
  env_default LOG_JSON true
  env_default JWT_SECRET "$(token)"
  env_default INTERNAL_API_TOKEN "$(token)"
  env_default CREDENTIAL_KEYS "k1:$(python3 -c 'import os,base64; print(base64.b64encode(os.urandom(32)).decode())')"
  env_default CREDENTIAL_ACTIVE_KEY_ID k1
  env_default POSTGRES_PASSWORD "$(python3 -c 'import secrets; print(secrets.token_hex(24))')"
  env_default RADIUS_SHARED_SECRET "$(python3 -c 'import secrets; print(secrets.token_hex(12))')"
  env_default TRUSTED_HOSTS "localhost,127.0.0.1,backend"
  env_default SSH_STRICT_HOST_KEY true
  env_default DEVICE_MAX_SESSIONS 2
  env_default DISCOVERY_MAX_PREFIX 22
  env_default NAC_FAIL_MODE closed
  # Siyosatlardagi "time_window" soatlari shu mintaqa bo'yicha hisoblanadi.
  env_default TIMEZONE "$(timedatectl show -p Timezone --value 2>/dev/null || cat /etc/timezone 2>/dev/null || echo UTC)"
  env_default RADIUS_REFERENCE_SERVER_ENABLED false
  env_default DEVICE_WATCH_ENABLED true
  env_default SNMP_TRAP_PORT 1162
  env_default NAC_SYNC_ENABLED true
  env_default DHCP_PROBE_PORT 1067
  env_default DHCP_PORT 67
  env_default TACACS_SECRET "$(python3 -c 'import secrets; print(secrets.token_hex(16))')"
  env_default TACACS_PORT 49
  env_set INTERNAL_ALLOWED_NETWORKS "127.0.0.1/32,172.28.0.50/32"
  env_set CONTROLLER_IPS "$IP"
  env_set RADIUS_CLIENT_SUBNETS "$SUBNETS"
  env_set DISCOVERY_ALLOWED_SUBNETS "$SUBNETS"
  if [ -n "$GUEST_VLAN" ]; then env_set NAC_GUEST_VLAN "$GUEST_VLAN"; else env_default NAC_GUEST_VLAN 20; fi
  if [ -n "$QUARANTINE_VLAN" ]; then env_set NAC_QUARANTINE_VLAN "$QUARANTINE_VLAN"; else env_default NAC_QUARANTINE_VLAN 999; fi
  if [ -n "$HTTP_PORT" ]; then env_set HTTP_PORT "$HTTP_PORT"; else env_default HTTP_PORT 80; fi
  ok "server IP: $IP"
  ok "switch tarmoqlari: $SUBNETS"
}

make_certs() {
  local c=$RADIUS/certs k=$RADIUS/ca-private t
  if [ ! -f "$k/ca.key" ] || [ ! -f "$c/ca.pem" ]; then
    [ ! -f "$c/ca.pem" ] || die "$c/ca.pem bor, lekin CA kaliti yo'q: zaxiradan tiklang"
    openssl req -x509 -newkey rsa:3072 -nodes -sha256 -days 3650 -keyout "$k/ca.key" -out "$c/ca.pem" \
      -subj "/O=NAC Console/CN=NAC Console RADIUS CA" -addext basicConstraints=critical,CA:TRUE \
      -addext keyUsage=critical,keyCertSign,cRLSign 2>/dev/null
    ok "RADIUS CA yaratildi (10 yil)"
  fi
  if [ ! -f "$c/server.pem" ] || ! openssl x509 -checkend 2592000 -noout -in "$c/server.pem" >/dev/null; then
    t=$(mktemp -d)
    openssl req -newkey rsa:2048 -nodes -sha256 -keyout "$t/server.key" -out "$t/s.csr" \
      -subj "/O=NAC Console/CN=radius.nac.local" 2>/dev/null
    printf 'basicConstraints=CA:FALSE\nkeyUsage=digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\nsubjectAltName=DNS:radius.nac.local\n' > "$t/ext"
    openssl x509 -req -in "$t/s.csr" -CA "$c/ca.pem" -CAkey "$k/ca.key" -set_serial "0x$(openssl rand -hex 16)" \
      -days 825 -sha256 -extfile "$t/ext" -out "$t/server.pem" 2>/dev/null
    openssl verify -CAfile "$c/ca.pem" "$t/server.pem" >/dev/null || die "RADIUS sertifikati tekshiruvdan o'tmadi"
    mv "$t/server.key" "$t/server.pem" "$c/"; rm -rf "$t"
    ok "RADIUS server sertifikati yaratildi (825 kun; skript muddati tugashiga 30 kun qolganda yangilaydi)"
  fi
}

write_radius() {
  say "4/6  FreeRADIUS"
  install -d -m 755 "$STATE" "$RADIUS"
  install -d -m 750 "$RADIUS/certs"
  install -d -m 700 "$RADIUS/ca-private"
  make_certs
  NAC_RADIUS_DIR=$RADIUS "$ROOT/deploy/radius-cert.sh" init
  {
    echo "# deploy/install.sh yaratadi: qo'lda o'zgartirmang."
    echo "# Tarmoq qo'shish: sudo ./deploy/install.sh --subnets 192.0.2.0/24,198.51.100.0/24"
    local n=0 net
    for net in ${SUBNETS//,/ }; do
      n=$((n + 1))
      printf 'client nac-mgmt-%d {\n\tipaddr = %s\n\tsecret = "$ENV{RADIUS_SHARED_SECRET}"\n\trequire_message_authenticator = yes\n\tnas_type = other\n}\n' "$n" "$net"
    done
  } > "$RADIUS/clients.conf"
  if [ ! -f "$RADIUS/users" ]; then
    printf '# 802.1X foydalanuvchilari. Boshqarish: sudo ./deploy/radius-user.sh add|del|list\n' > "$RADIUS/users"
  fi
  chown -R "root:$RADIUS_GID" "$RADIUS/certs" "$RADIUS/users" "$RADIUS/clients.conf"
  chmod 640 "$RADIUS"/certs/* "$RADIUS/users" "$RADIUS/clients.conf"
  chmod -R u=rwX,go= "$RADIUS/ca-private"
  ok "clients.conf, users, sertifikatlar: deploy/state/radius/"
}

check_radius() {
  # Yangilashda FreeRADIUS ishlab turadi va statik IP'si band: tekshiruv konteyneri boshqa IP oladi.
  local t rc=0; t=$(mktemp -d)
  printf 'services:\n  freeradius:\n    networks: !override { default: {} }\n' > "$t/check.yml"
  (cd "$ROOT/backend" && COMPOSE_FILE="$(env_get COMPOSE_FILE):$t/check.yml" \
    docker compose run --rm --no-deps -T freeradius -XC) > "$t/log" 2>&1 || rc=$?
  [ $rc = 0 ] || tail -20 "$t/log" >&2
  rm -rf "$t"
  [ $rc = 0 ] || die "FreeRADIUS konfiguratsiyasi xato (ishlab turgan xizmatga tegilmadi)"
}

port_owner() {  # tcp|udp PORT: portni band qilgan dastur nomi (bo'sh = port bo'sh)
  local flag=-lntpH out; [ "$1" = tcp ] || flag=-lnupH
  out=$(ss "$flag" "sport = :$2" 2>/dev/null) || return 0
  [ -n "$out" ] || return 0
  out=$(sed -n 's/.*users:(("\([^"]*\)".*/\1/p' <<<"$out" | head -1)
  [ -n "$out" ] || out="boshqa dastur"
  echo "$out"
}

free_ports() {  # portlarni serverdagi boshqa dasturlardan bo'shatadi; o'z konteynerlarimizga tegmaydi
  local unit port owner new
  for unit in freeradius radiusd; do
    if systemctl is-active --quiet "$unit" 2>/dev/null || systemctl is-enabled --quiet "$unit" 2>/dev/null; then
      systemctl disable --now "$unit" >/dev/null 2>&1 || die "serverdagi eski $unit xizmati to'xtamadi: systemctl status $unit"
      warn "serverda oldin o'rnatilgan $unit to'xtatildi: 1812/1813 portlari NAC Console'ga kerak"
      warn "sozlamalari o'chirilmadi. Qaytarish: panelni to'xtatib, sudo systemctl enable --now $unit"
    fi
  done
  if [ -z "$(compose ps --status running --quiet freeradius)" ]; then
    for port in 1812 1813; do
      owner=$(port_owner udp "$port")
      [ -z "$owner" ] || die "UDP $port portini \"$owner\" band qilgan. Uni to'xtatib, skriptni qayta ishga tushiring (ko'rish: sudo ss -lnup)"
    done
  fi
  port=$(env_get HTTP_PORT)
  if [ "$(compose port proxy 80 2>/dev/null | sed 's/.*://')" != "$port" ]; then
    owner=$(port_owner tcp "$port")
    if [ -n "$owner" ]; then
      [ -z "$HTTP_PORT" ] || die "$port portini \"$owner\" band qilgan: --http-port bilan boshqa port bering"
      for new in 8080 8081 8088 8888; do [ -n "$(port_owner tcp "$new")" ] || break; new=""; done
      [ -n "$new" ] || die "$port va zaxira portlar band: --http-port bilan bo'sh port bering"
      env_set HTTP_PORT "$new"
      warn "$port portini \"$owner\" band qilgan, unga tegilmadi: panel $new portida ochiladi"
    fi
  fi
  port=$(env_get DHCP_PORT)
  if [ "$(compose port --protocol udp backend 1067 2>/dev/null | sed 's/.*://')" != "$port" ]; then
    owner=$(port_owner udp "$port")
    if [ -n "$owner" ]; then
      for new in 6767 6768 6769; do [ -n "$(port_owner udp "$new")" ] || break; new=""; done
      [ -n "$new" ] || die "UDP $port va zaxira portlar band: backend/.env faylida DHCP_PORT ga bo'sh port yozing"
      env_set DHCP_PORT "$new"
      warn "UDP $port portini \"$owner\" band qilgan, unga tegilmadi: DHCP orqali qurilma turini aniqlash ishlamaydi, qolgan hammasi ishlaydi"
    fi
  fi
}

tacacs_port() {  # TACACS+ porti band bo'lsa boshqasi: switch'da "port 4949" deb yoziladi
  local port owner
  port=$(env_get TACACS_PORT)
  [ "$(compose port backend 1049 2>/dev/null | sed 's/.*://')" != "$port" ] || return 0
  owner=$(port_owner tcp "$port")
  [ -n "$owner" ] || return 0
  [ -z "$(port_owner tcp 4949)" ] || die "TCP $port va 4949 portlari band: backend/.env faylida TACACS_PORT ga bo'sh port yozing"
  env_set TACACS_PORT 4949
  warn "TCP $port portini \"$owner\" band qilgan, unga tegilmadi: TACACS+ 4949 portida ishlaydi"
}

start_stack() {
  say "5/6  Dasturni yig'ish va ishga tushirish (birinchi marta 5-15 daqiqa)"
  compose config --quiet
  compose pull --quiet postgres redis proxy freeradius
  # Kam RAM'li serverda ikkita og'ir yig'ish bir vaqtda ketmasin.
  compose build --quiet backend && ok "backend yig'ildi"
  compose build --quiet frontend && ok "panel yig'ildi"
  check_radius
  ok "FreeRADIUS konfiguratsiyasi to'g'ri"
  free_ports
  tacacs_port
  local log; log=$(mktemp)
  if ! compose up -d --no-build --remove-orphans >"$log" 2>&1; then
    compose ps -a
    printf '\n' >&2; tail -5 "$log" >&2; rm -f "$log"
    die "konteynerlar ishga tushmadi, sababi yuqorida (batafsil: cd backend && docker compose logs)"
  fi
  rm -f "$log"
  # Bog'langan fayl (users, clients.conf, sertifikat) o'zgarganini faqat qayta ishga tushganda o'qiydi.
  compose restart -t 3 freeradius proxy >/dev/null 2>&1
  local i
  for i in $(seq 60); do
    curl -fsS -m 3 http://127.0.0.1:8000/health/ready >/dev/null 2>&1 && break
    [ "$i" -lt 60 ] || die "backend 2 daqiqada tayyor bo'lmadi: cd backend && docker compose logs backend"
    sleep 2
  done
  ok "backend tayyor"
}

create_user() {  # LOGIN PAROL [qo'shimcha parametrlar]; 2 = bunday foydalanuvchi bor
  local login=$1 out; shift
  if out=$(NPW=$1 compose exec -T -e NPW backend sh -c 'python -m app.cli user create "$@" --password "$NPW"' sh "$login" "${@:2}" 2>&1); then return 0; fi
  case $out in *conflict*) return 2 ;; esac
  printf '%s\n' "$out" | tail -3 >&2
  die "$login foydalanuvchisi yaratilmadi"
}

bootstrap() {
  say "6/6  Foydalanuvchilar va RADIUS'ni panelga bog'lash"
  local pw rc u
  if [ ! -f "$STATE/admin.txt" ]; then
    pw="Nac-$(python3 -c 'import secrets; print(secrets.token_hex(6))')-A7"
    rc=0; create_user admin "$pw" --role ADMIN || rc=$?
    if [ $rc = 0 ]; then
      (umask 077; printf 'login: admin\nparol: %s\n' "$pw" > "$STATE/admin.txt")
      ok "admin yaratildi"
    else
      ok "admin allaqachon bor, paroli o'zgarmadi"
    fi
  fi
  for u in svc-scheduler svc-cli; do
    create_user "$u" "Svc-$(token)-A7" --role NETWORK_ADMIN --service-account || true
  done
  ok "xizmat foydalanuvchilari: svc-scheduler, svc-cli"
  if compose exec -T backend python -m app.cli radius register nac-freeradius "$IP" >/dev/null 2>/tmp/nac-reg.$$; then
    ok "FreeRADIUS panelda ro'yxatdan o'tdi (nac-freeradius)"
  else
    warn "RADIUS serverini ro'yxatdan o'tkazib bo'lmadi: $(tail -1 /tmp/nac-reg.$$)"
  fi
  rm -f /tmp/nac-reg.$$
}

summary() {
  local port url code
  port=$(env_get HTTP_PORT); url="http://$IP"; [ "$port" = 80 ] || url="$url:$port"
  code=$(curl -s -o /dev/null -m 15 -w '%{http_code}' "http://127.0.0.1:$port/login" || true)
  [ "$code" = 200 ] || warn "panel javobi: ${code:-000} (cd backend && docker compose logs frontend proxy)"
  [ -n "$(compose ps --status running --quiet freeradius)" ] || warn "FreeRADIUS ishlamayapti: docker compose logs freeradius"
  cat <<X

  ------------------------------------------------------------
   Panel:          $url
   Login/parol:    sudo cat $STATE/admin.txt
   RADIUS server:  $IP   (UDP 1812 / 1813, CoA 3799)
   RADIUS kaliti:  sudo grep RADIUS_SHARED_SECRET $ENV_FILE
   802.1X CA:      $RADIUS/certs/ca.pem  (kompyuterlarga o'rnatiladi)

   Foydalanuvchi:  sudo ./deploy/radius-user.sh add LOGIN
   Switch sozlash: INSTALL.md, 5-bo'lim
  ------------------------------------------------------------
X
}

if [ $PREPARE_ONLY = 1 ]; then
  write_env
  write_radius
  echo; ok "faqat sozlama fayllari yaratildi"
  exit 0
fi
check_system
install_packages
write_env
write_radius
start_stack
bootstrap
summary
