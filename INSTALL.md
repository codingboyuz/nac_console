# NAC Console: o'rnatish va switch'larni ulash

Noldan ishlaydigan tizimgacha to'liq tartib: server, FreeRADIUS, panel, switch buyruqlari, tekshirish.
Panel bo'limlari rasmlar bilan: **[docs/QOLLANMA.md](docs/QOLLANMA.md)**. Dastur haqida: [ABOUT.md](ABOUT.md).

| Bosqich | Qayerda | Natija |
|---|---|---|
| [1. Talablar](#1-talablar) | | nima kerakligi aniq |
| [2. Serverga o'rnatish](#2-serverga-ornatish-bitta-buyruq) | Ubuntu | panel va FreeRADIUS ishlaydi |
| [3. Panelga birinchi kirish](#3-panelga-birinchi-kirish) | brauzer | admin paroli almashtirilgan |
| [4. Qaysi switch'lar mos](#4-qaysi-switchlar-mos) | | platforma tanlangan |
| [5. Switch'ni sozlash](#5-switchni-sozlash) | switch konsoli | SSH va SNMP ochiq |
| [6. Switch'ni panelga qo'shish](#6-switchni-panelga-qoshish) | brauzer | holati ONLINE |
| [7. 802.1X / MAB ni yoqish](#7-8021x--mab-ni-portlarda-yoqish) | brauzer yoki switch | portlar himoyalangan |
| [8. Foydalanuvchi va qurilmalar](#8-foydalanuvchilar-va-qurilmalar) | server, brauzer | kim qaysi VLAN'ga tushadi |
| [9. Tekshirish](#9-tekshirish) | | hammasi isbotlangan |
| [10. Aloqa uzilishi va xabarlar](#10-aloqa-uzilsa-dastur-qachon-sezadi) | switch, server | tez xabar, email va Telegram |
| [11. Muammolar](#11-muammolar-va-yechimlar) | | |
| [12. Yangilash, zaxira, o'chirish](#12-yangilash-zaxira-ochirish) | | |

Misollarda quyidagi manzillar ishlatilgan. **O'zingiznikiga almashtiring:**

| Belgi | Ma'nosi | Misol |
|---|---|---|
| `<SERVER_IP>` | NAC Console serveri | `192.168.10.10` |
| `<SWITCH_IP>` | switch boshqaruv IP'si | `192.168.10.21` |
| `<GATEWAY>` | tarmoq shlyuzi | `192.168.10.1` |
| `<ADMIN_PAROL>` | switch'dagi `nacadmin` paroli | o'zingiz o'ylab toping |
| `<ENABLE_PAROL>` | Cisco enable secret | o'zingiz o'ylab toping |
| `<AUTH_KALIT>`, `<PRIV_KALIT>` | SNMPv3 kalitlari, kamida 8 belgi | o'zingiz o'ylab toping |
| `<RADIUS_KALIT>` | RADIUS umumiy kaliti | o'rnatuvchi yaratadi ([2.3](#23-ornatishdan-keyin)) |

---

## Qanday ishlaydi

```text
 Kompyuter ──802.1X/MAB──► Switch ──RADIUS 1812/1813──► FreeRADIUS ──► NAC Console (siyosat)
                             ▲                                              │
                             └──── VLAN 10 / 20 / 999 yoki rad etish ◄──────┘

 NAC Console ──SSH 22──────► Switch   buyruqlar, sozlash, zaxira
 NAC Console ──ping, SSH───► Switch   ishlab turibdimi (har soniyada)
 NAC Console ──SNMP 161────► Switch   CPU har 30 soniyada, portlar har 60 soniyada
 Switch ──────trap 162─────► NAC Console   port uzildi yoki ulandi (darhol)
 NAC Console ──CoA 3799────► Switch   sessiyani uzish, qayta tekshirish
```

Standart siyosat (panelda o'zgartiriladi), yuqoridan pastga:

| Tartib | Shart | Natija |
|---|---|---|
| 10 | qurilma bloklangan | rad etiladi |
| 100 | MAC ro'yxatdan o'tgan | VLAN **10** (xodim) |
| 200 | `guest` guruhida | VLAN **20** (mehmon) |
| oxirgi | qolgan hammasi | VLAN **999** (karantin) |

---

## 1. Talablar

**Server**

| | Kamida | Tavsiya |
|---|---|---|
| OS | Ubuntu 24.04+ yoki Debian 13+ | Ubuntu Server LTS |
| RAM | 2 GB + 1 GB swap | 4 GB |
| Disk | 8 GB bo'sh joy | 40 GB |
| CPU | 2 yadro | 4 yadro |
| Internet | faqat o'rnatish va yangilash paytida | |

- Serverga **statik IP** bering: switch'lar RADIUS'ni shu manzildan izlaydi.
- Docker'ni oldindan o'rnatish shart emas, skript o'zi o'rnatadi.

**Tarmoqda ochiq bo'lishi kerak**

| Yo'nalish | Port | Vazifasi |
|---|---|---|
| brauzer → server | TCP 80 | panel |
| switch → server | UDP 1812, 1813 | RADIUS |
| switch → server | UDP 162 | SNMP trap: port o'zgarishi haqida darhol xabar |
| switch/router → server | UDP 67 | DHCP so'rovining nusxasi: qurilma turini aniqlash (ixtiyoriy, [7.5](#75-nac-qurilmalari-radiussiz)) |
| server → qurilmalar | TCP 22, 135, 445, 554, 3389, 9100, 62078 | qurilma turini aniqlash (ixtiyoriy) |
| server → switch | ICMP | switch ishlayotganini tekshirish |
| server → switch | TCP 22 | SSH |
| server → switch | UDP 161 | SNMP |
| server → switch | UDP 3799 | CoA |

> Docker ochgan portlar `ufw` qoidalarini chetlab o'tadi. 67, 80, 162, 1812 va 1813 portlarini
> begona tarmoqlardan tashqi firewall yoki router'da yoping.

---

## 2. Serverga o'rnatish (bitta buyruq)

### 2.1 Kodni olish

```bash
sudo apt update && sudo apt install -y git
sudo git clone https://github.com/codingboyuz/nac_console.git /opt/nac_console
cd /opt/nac_console
```

### 2.2 O'rnatish

```bash
sudo ./deploy/install.sh
```

Server bir nechta tarmoqqa ulangan yoki switch'lar boshqa tarmoqda bo'lsa, aniq ko'rsating:

```bash
sudo ./deploy/install.sh --ip <SERVER_IP> --subnets 192.168.10.0/24,192.168.20.0/24
```

| Parametr | Vazifasi | Standart |
|---|---|---|
| `--ip` | switch'lar ko'radigan server IP'si | o'zi topadi |
| `--subnets` | RADIUS so'rov yuborishi mumkin bo'lgan tarmoqlar | server tarmog'i |
| `--guest-vlan` | mehmon VLAN | 20 |
| `--quarantine-vlan` | karantin VLAN | 999 |
| `--http-port` | panel porti | 80 |
| `--prepare-only` | faqat sozlama fayllarini yaratadi | |

Skript ketma-ket bajaradigan ishlar:

1. OS, RAM va diskni tekshiradi.
2. Docker, Compose, OpenSSL va Python'ni o'rnatadi (yo'q bo'lsa).
3. `backend/.env` ni yaratadi: ma'lumotlar bazasi paroli, JWT, shifrlash kaliti, RADIUS kaliti tasodifiy tanlanadi.
4. **FreeRADIUS'ni to'liq sozlaydi:** CA va server sertifikati, `clients.conf`, PEAP/TTLS/TLS, NAC Console bilan aloqa.
5. Backend va panelni yig'adi, FreeRADIUS konfiguratsiyasini tekshiradi, hammasini ishga tushiradi.
6. `admin` va xizmat foydalanuvchilarini yaratadi, FreeRADIUS'ni panelda `nac-freeradius` nomi bilan ro'yxatdan o'tkazadi.

Skriptni qayta ishga tushirish xavfsiz: mavjud parollar, kalitlar, sertifikatlar va foydalanuvchilar saqlanadi.

**Server band bo'lsa, skript o'zi hal qiladi:**

| Holat | Skript nima qiladi |
|---|---|
| Serverda oldindan FreeRADIUS o'rnatilgan | xizmatini to'xtatadi va avtomatik yonishini o'chiradi; paket va `/etc/freeradius` sozlamalari qoladi, lekin foydalanuvchi va switch'lari yangisiga ko'chirilmaydi |
| 80-port band (nginx, apache ...) | u dasturga tegmaydi, panelni 8080 (yoki keyingi bo'sh) portda ochadi |
| `backend/.env` da `<...>` qiymatlar qolgan | ularni qaytadan yaratadi; mavjud bazaning paroliga tegmaydi |
| 1812/1813 ni boshqa dastur band qilgan | to'xtaydi va dastur nomini aytadi |

### 2.3 O'rnatishdan keyin

```bash
sudo cat deploy/state/admin.txt                      # panel logini va paroli
sudo grep RADIUS_SHARED_SECRET backend/.env          # switch'ga yoziladigan RADIUS kaliti
```

Holatni ko'rish (bundan keyin `docker compose` buyruqlari doim `backend` papkasida, `sudo` bilan):

```bash
cd /opt/nac_console/backend
sudo docker compose ps
```

`backend`, `worker`, `beat`, `postgres`, `redis` `healthy`, `frontend`, `proxy`, `freeradius` esa `Up` bo'lishi kerak.

---

## 3. Panelga birinchi kirish

1. Brauzerda `http://<SERVER_IP>` ni oching.
2. `admin` va `deploy/state/admin.txt` dagi parol bilan kiring.
3. Parolni almashtiring, so'ng serverdagi faylni o'chiring: `sudo rm /opt/nac_console/deploy/state/admin.txt`.
4. **RADIUS serverlar** sahifasida `nac-freeradius` borligini tekshiring. Uni qo'lda qo'shish shart emas.

---

## 4. Qaysi switch'lar mos

| Platforma (panelda) | Qurilmalar | Ulanish | 802.1X | MAB | CoA | Haqiqiy qurilmada sinalganmi |
|---|---|---|---|---|---|---|
| `cisco_ios` | Catalyst, IOS 15.2+ / IOS-XE | SSH, SNMP | ha | ha | ha | **qisman:** virtual IOSvL2 15.2 da SSH, SNMPv3, 802.1X, CoA ishladi. MAB o'sha image'da boshlanmadi |
| `huawei_vrp` | S5700, S5735, S6700, AR | SSH, SNMP, NETCONF | ha | ha | ha | yo'q, faqat emulyatorda |
| `huawei_vrpv8` | CloudEngine CE | SSH, SNMP, NETCONF | ha | ha | ha | yo'q, faqat emulyatorda |
| `cisco_nxos` | Nexus | SSH, SNMP | modelga bog'liq | 802.1X bilan birga | yo'q | yo'q, faqat emulyatorda |
| `cisco_smb` | CBS250/350, SG350 | SSH, SNMP | ha | ha | yo'q | yo'q, faqat emulyatorda |
| `tplink_jetstream` | T1600G, T2600G, SG3xxx | SSH, SNMP | ha | ha | yo'q | yo'q, faqat emulyatorda |
| `tplink_omada` | Omada Controller boshqaradigan switch | Open API | yo'q | yo'q | yo'q | yo'q |

- **Sinalmagan platformani** avval bitta test switch va bitta test portda tekshiring.
  Ro'yxat: [`backend/docs/HARDWARE_VALIDATION.md`](backend/docs/HARDWARE_VALIDATION.md).
- Buyruqlar versiyaga qarab biroz farq qilishi mumkin. Switch buyruqni rad etsa, o'sha model hujjatiga qarang.
- **CoA yo'q** bo'lsa, panel "Uzish" tugmasi ishlamaydi: port `shutdown` / `no shutdown` qilinadi.

---

## 5. Switch'ni sozlash

Tartib hamma vendorda bir xil:

```text
1) nom va boshqaruv IP → 2) VLAN 10/20/999 → 3) SSH va foydalanuvchi → 4) SNMPv3 → 5) saqlash
→ 6-bo'lim: panelga qo'shish → 7-bo'lim: RADIUS va 802.1X
```

> **Qoidalar.** Buyruqlarni **konsol kabeli** orqali kiriting: IP yoki AAA xato bo'lsa SSH uziladi.
> Uplink portda (router yoki boshqa switch'ga ketgan port) 802.1X ni **hech qachon** yoqmang.
> 802.1X'ni avval bitta portda sinang.

### 5.1 Cisco Catalyst (IOS / IOS-XE)

Bu ketma-ketlik IOS 15.2 da sinalgan. Misolda uplink `GigabitEthernet0/0`, boshqaruv VLAN'i 1.

**1-qadam. Nom, VLAN va boshqaruv IP**

```text
enable
configure terminal
 hostname SW-01
 no ip domain-lookup
 ip domain-name nac.local
 vtp mode transparent
 vlan 10
  name EMPLOYEE
 vlan 20
  name GUEST
 vlan 999
  name QUARANTINE
  exit
 interface Vlan1
  description MGMT
  ip address <SWITCH_IP> 255.255.255.0
  no shutdown
  exit
```

Shlyuz: L3 switch'da birinchi, L2 switch'da (`ip routing` yoqilmagan) ikkinchi buyruq:

```text
 ip route 0.0.0.0 0.0.0.0 <GATEWAY>
 ip default-gateway <GATEWAY>
```

**2-qadam. Foydalanuvchi, AAA va SSH**

`username` qatori `aaa new-model` dan **oldin** yozilsin, aks holda switch'ga kira olmay qolasiz.

```text
 username nacadmin privilege 15 secret <ADMIN_PAROL>
 enable secret <ENABLE_PAROL>
 aaa new-model
 aaa authentication login default local
 aaa authorization exec default local
 ip access-list standard NAC-MGMT
  permit 192.168.10.0 0.0.0.255
  exit
 crypto key generate rsa general-keys modulus 2048
 ip ssh version 2
 line vty 0 4
  access-class NAC-MGMT in
  login authentication default
  transport input ssh
  exec-timeout 15 0
  exit
```

`permit` qatorida NAC serveri va o'z kompyuteringiz turgan tarmoqni yozing.
Switch'da `line vty 5 15` ham bo'lsa, xuddi shu sozlamani unga ham bering.

**3-qadam. SNMPv3**

```text
 snmp-server view NACVIEW iso included
 snmp-server group NACGRP v3 priv read NACVIEW access NAC-MGMT
 snmp-server user nacmon NACGRP v3 auth sha <AUTH_KALIT> priv aes 128 <PRIV_KALIT>
```

SNMPv3 foydalanuvchisi `show running-config` da ko'rinmaydi, `show snmp user` bilan tekshiring.

Port o'zgarishi haqida darhol xabar (trap). Busiz ham ishlaydi, lekin o'zgarish 60 soniyagacha kechikadi:

```text
 snmp-server enable traps snmp linkdown linkup coldstart warmstart
 snmp-server trap-source Vlan1
 snmp-server host <SERVER_IP> version 3 priv nacmon
```

`trap-source` paneldagi boshqaruv IP'si turgan interfeys bo'lsin: panel switch'ni shu manzildan taniydi.

**4-qadam. Avtomatik qaytarish (rollback) uchun arxiv**

Panel xavfli o'zgarishni taymer bilan yuboradi: aloqa uzilsa, switch o'zi eski holatga qaytadi. Buning uchun arxiv kerak.

```text
 archive
  path flash:/nac-archive
  maximum 5
  exit
 end
write memory
```

Ba'zi modellarda disk nomi `flash:` emas, `flash0:` yoki `bootflash:`. `show file systems` bilan bilib oling.

**5-qadam. Tekshirish**

```text
show ip interface brief | include Vlan
show ip ssh
show snmp user
ping <SERVER_IP>
```

### 5.2 Huawei S-series (VRP V200R0xx)

```text
system-view
 sysname SW-01
 vlan batch 10 20 999
 interface Vlanif1
  ip address <SWITCH_IP> 255.255.255.0
  quit
 ip route-static 0.0.0.0 0.0.0.0 <GATEWAY>

 acl number 2000
  rule 5 permit source <SERVER_IP> 0
  rule 10 permit source 192.168.10.0 0.0.0.255
  quit

 rsa local-key-pair create
 stelnet server enable
 aaa
  local-user nacadmin password irreversible-cipher <ADMIN_PAROL>
  local-user nacadmin privilege level 15
  local-user nacadmin service-type ssh
  quit
 ssh user nacadmin authentication-type password
 ssh user nacadmin service-type stelnet
 user-interface vty 0 4
  authentication-mode aaa
  protocol inbound ssh
  acl 2000 inbound
  quit

 snmp-agent
 snmp-agent sys-info version v3
 snmp-agent mib-view included nac-view iso
 snmp-agent group v3 nac-group privacy read-view nac-view acl 2000
 snmp-agent usm-user v3 nacmon group nac-group
 snmp-agent usm-user v3 nacmon authentication-mode sha <AUTH_KALIT>
 snmp-agent usm-user v3 nacmon privacy-mode aes128 <PRIV_KALIT>
 snmp-agent target-host trap address udp-domain <SERVER_IP> params securityname nacmon v3 privacy
 snmp-agent trap source Vlanif1
 snmp-agent trap enable
 quit
save
```

- Oxirgi uchta `snmp-agent` qatori port o'zgarishi haqida darhol xabar beradi. Ular haqiqiy Huawei'da sinalmagan,
  rad etilsa o'tkazib yuboring: o'zgarish 60 soniyagacha kechikadi.
- V200R020 va yangisida SSH uchun yana: `ssh server-source -i Vlanif1`.
- 802.1X yangi (unified) rejimda ishlaydi. Tekshirish: `display authentication mode`.
  Kerak bo'lsa `authentication unified-mode`, lekin bu **switch'ni qayta yuklaydi**.
- Tekshirish: `display ssh server status`, `display snmp-agent usm-user`, `ping <SERVER_IP>`.

### 5.3 Huawei CloudEngine (VRP V8)

Farqi: o'zgarishlar `commit` bilan kuchga kiradi.

```text
system-view
 sysname SW-01
 vlan batch 10 20 999
 interface MEth0/0/0
  ip address <SWITCH_IP> 255.255.255.0
  quit
 stelnet server enable
 aaa
  local-user nacadmin password irreversible-cipher <ADMIN_PAROL>
  local-user nacadmin service-type ssh
  local-user nacadmin level 3
  quit
 ssh user nacadmin
 ssh user nacadmin authentication-type password
 ssh user nacadmin service-type stelnet
 user-interface vty 0 4
  authentication-mode aaa
  protocol inbound ssh
  quit
 snmp-agent
 snmp-agent sys-info version v3
 snmp-agent mib-view included nac-view iso
 snmp-agent group v3 nac-group privacy read-view nac-view
 snmp-agent usm-user v3 nacmon group nac-group
 snmp-agent usm-user v3 nacmon authentication-mode sha <AUTH_KALIT>
 snmp-agent usm-user v3 nacmon privacy-mode aes128 <PRIV_KALIT>
 commit
 quit
save
```

### 5.4 Cisco Nexus (NX-OS)

```text
configure terminal
 hostname SW-01
 vlan 10,20,999
 interface mgmt0
  ip address <SWITCH_IP>/24
  no shutdown
 vrf context management
  ip route 0.0.0.0/0 <GATEWAY>
 feature ssh
 username nacadmin password <ADMIN_PAROL> role network-admin
 snmp-server user nacmon network-operator auth sha <AUTH_KALIT> priv aes-128 <PRIV_KALIT>
end
copy running-config startup-config
```

### 5.5 Cisco Small Business (CBS / SG)

```text
configure
 hostname SW-01
 vlan 10,20,999
 interface vlan 1
  ip address <SWITCH_IP> 255.255.255.0
  exit
 ip default-gateway <GATEWAY>
 username nacadmin password <ADMIN_PAROL> privilege 15
 ip ssh server
 exit
write memory
```

SNMPv3'ni bu seriyada web-interfeysda yoqish osonroq: **SNMP → Users** (SHA, AES).

### 5.6 TP-Link JetStream

```text
enable
configure
 hostname SW-01
 vlan 10,20,999
 exit
 interface vlan 1
  ip address <SWITCH_IP> 255.255.255.0
  exit
 user name nacadmin privilege admin password <ADMIN_PAROL>
 ip ssh server
 exit
copy running-config startup-config
```

SNMPv3 web-interfeysda: **Maintenance → SNMP → SNMP v3**.
RADIUS kaliti bu switch'larda **31 belgidan** oshmasin (o'rnatuvchi yaratgan kalit 24 belgi, mos).

---

## 6. Switch'ni panelga qo'shish

**1. Credential'lar** (chap menyu → **Credentiallar**). Ikkita yarating:

| | CLI | SNMP |
|---|---|---|
| Tur | `cli` | `snmp_v3` |
| Foydalanuvchi | `nacadmin` | `nacmon` |
| Parol / kalit | `<ADMIN_PAROL>` | Auth: `SHA` + `<AUTH_KALIT>`, Priv: `AES128` + `<PRIV_KALIT>` |
| Super / enable | Cisco: `<ENABLE_PAROL>` | |

**2. Qurilma** (**Qurilmalar** → qo'shish):

| Maydon | Cisco misoli | Huawei misoli |
|---|---|---|
| Hostname | `SW-01` | `SW-01` |
| Boshqaruv IP | `<SWITCH_IP>` | `<SWITCH_IP>` |
| Platforma | Cisco IOS | Huawei VRP |
| Protokol / port | `ssh` / 22 | `ssh` / 22 |
| CLI va SNMP credential | yuqoridagilar | yuqoridagilar |
| Boshqaruv interfeysi | `Vlan1` | `Vlanif1` |
| Boshqaruv VLAN | `1` | `1` |
| Uplink portlar | `GigabitEthernet0/0` | `GigabitEthernet0/0/24` |

**Uplink portlarni albatta yozing:** panel ularni tasodifan uzib qo'yishdan himoya qiladi.

**3. Tekshirish.** Qurilma sahifasida **Ulanishni tekshirish** ni bosing. Holat **ONLINE** bo'ladi va
switch'ning SSH kaliti eslab qolinadi. Portlar yorlig'i birinchi ochilganda ro'yxat switch'dan o'qiladi.

---

## 7. 802.1X / MAB ni portlarda yoqish

### 7.1 Panel orqali (tavsiya etiladi)

**RADIUS serverlar** sahifasi, provisioning qismi:

1. **RADIUS server:** `nac-freeradius`, **Qurilma:** switch'ingiz.
2. **Access portlar:** avval bitta test port, masalan `GigabitEthernet0/1`.
3. **Rejim:** `both` (avval 802.1X, bo'lmasa MAB). **Guest VLAN** 20, **Karantin VLAN** 999.
4. Preview'ni oching va buyruqlarni o'qing: panel nima yuborishini to'liq ko'rsatadi.
5. Avval dry-run, keyin tasdiqlab yuboring.

### 7.2 Qo'lda: Cisco IOS

Panel yuboradigan buyruqlarning o'zi. `<RADIUS_KALIT>` serverdagi `RADIUS_SHARED_SECRET` bilan bir xil bo'lsin.

```text
configure terminal
 aaa new-model
 ip radius source-interface Vlan1
 radius server NAC
  address ipv4 <SERVER_IP> auth-port 1812 acct-port 1813
  key <RADIUS_KALIT>
  timeout 5
  retransmit 3
  exit
 aaa group server radius NAC-GROUP
  server name NAC
  exit
 aaa authentication dot1x default group NAC-GROUP
 aaa authorization network default group NAC-GROUP
 aaa accounting dot1x default start-stop group NAC-GROUP
 aaa accounting update newinfo periodic 15
 aaa server radius dynamic-author
  client <SERVER_IP> server-key <RADIUS_KALIT>
  port 3799
  exit
 radius-server attribute 6 on-for-login-auth
 radius-server attribute 8 include-in-access-req
 radius-server attribute 25 access-request include
 radius-server vsa send authentication
 radius-server vsa send accounting
 dot1x system-auth-control
```

> `port 3799` **majburiy**: Cisco odatda CoA'ni 1700-portda kutadi, NAC Console esa 3799 ga yuboradi.

Himoyalanadigan har bir port uchun:

```text
 interface GigabitEthernet0/1
  switchport mode access
  authentication host-mode multi-auth
  authentication order dot1x mab
  authentication priority dot1x mab
  authentication port-control auto
  authentication periodic
  authentication timer reauthenticate server
  authentication event server dead action authorize vlan 999
  authentication event server alive action reinitialize
  dot1x pae authenticator
  dot1x timeout tx-period 10
  authentication event fail action authorize vlan 999
  authentication event no-response action authorize vlan 20
  mab
  spanning-tree portfast
  exit
 end
write memory
```

Portdan himoyani olib tashlash:

```text
 interface GigabitEthernet0/1
  no authentication port-control auto
  no mab
  no dot1x pae authenticator
```

### 7.3 Qo'lda: Huawei S-series

```text
system-view
 radius-server template nac
  radius-server shared-key cipher <RADIUS_KALIT>
  radius-server authentication <SERVER_IP> 1812 weight 80
  radius-server accounting <SERVER_IP> 1813 weight 80
  radius-server retransmit 3 timeout 5
  quit
 radius-server authorization <SERVER_IP> shared-key cipher <RADIUS_KALIT>
 aaa
  authentication-scheme nac-auth
   authentication-mode radius
   quit
  accounting-scheme nac-acct
   accounting-mode radius
   accounting realtime 15
   quit
  domain default
   authentication-scheme nac-auth
   accounting-scheme nac-acct
   radius-server nac
   quit
  quit
 dot1x-access-profile name nac-dot1x
  quit
 mac-access-profile name nac-mac
  quit
 authentication-profile name nac-auth
  dot1x-access-profile nac-dot1x
  mac-access-profile nac-mac
  authentication event authen-server-down action authorize vlan 999
  authentication event authen-server-up action re-authen
  authentication event pre-authen action authorize vlan 20
  quit
 interface GigabitEthernet0/0/1
  port link-type access
  authentication-profile nac-auth
  quit
 quit
save
```

CloudEngine'da boshida `dot1x enable`, oxirida `commit` qo'shiladi.
Portdan olib tashlash: `interface ...` → `undo authentication-profile`.

### 7.4 Qo'lda: Nexus, Cisco SMB, TP-Link

```text
! Nexus (NX-OS)
feature dot1x
radius-server host <SERVER_IP> key <RADIUS_KALIT> auth-port 1812 acct-port 1813 authentication accounting
aaa group server radius NAC-GROUP
 server <SERVER_IP>
aaa authentication dot1x default group NAC-GROUP
aaa accounting dot1x default group NAC-GROUP
interface Ethernet1/1
 dot1x port-control auto
 dot1x mac-auth-bypass
```

```text
! Cisco Small Business
radius-server host <SERVER_IP> auth-port 1812 acct-port 1813 timeout 5 retransmit 3 key <RADIUS_KALIT> usage dot1.x
aaa authentication dot1x default radius
dot1x system-auth-control
dot1x mac-auth radius username groupsize 2 separator - lowercase
interface vlan 20
 dot1x guest-vlan
 exit
interface GigabitEthernet1/0/1
 dot1x authentication 802.1x mac
 dot1x host-mode multi-sessions
 dot1x radius-attributes vlan
 dot1x port-control auto
 dot1x guest-vlan enable
```

```text
! TP-Link JetStream
radius-server host <SERVER_IP> auth-port 1812 acct-port 1813 timeout 5 retransmit 3 key <RADIUS_KALIT>
aaa group radius NAC
 server <SERVER_IP>
 exit
aaa authentication dot1x default NAC
aaa accounting dot1x default NAC
dot1x system-auth-control
dot1x vlan-assignment
dot1x accounting
interface gigabitEthernet 1/0/1
 dot1x
 dot1x port-control auto
 dot1x port-method mac-based
 dot1x mab
```

---

### 7.5 NAC qurilmalari (RADIUS'siz)

Bu usulda switch'ga 802.1X yoki MAB yozilmaydi: dastur MAC jadvalini o'qiydi va port VLAN'ini SSH orqali o'zi
almashtiradi. EVE-NG'dagi virtual switch uchun ham mos.

1. Credential'dagi foydalanuvchi sozlash huquqiga ega bo'lsin (Cisco: `privilege 15` yoki enable secret).
2. **NAC qurilmalari → Switchlar → Sozlash**: "Bu switchda NAC ishlasin" ni yoqing.
3. Qurilmani portga ulang. Bir daqiqa ichida **Yangi ulanganlar** da chiqadi.
4. **Qo'shish** ni bosing, MAC'ning oxirgi 4 belgisini (`3a7f`) yoki boshini (`5000*`) yozing, VLAN'ni kiriting.
5. Port shu VLAN'ga o'tadi. Qurilma boshqa portga yoki boshqa switch'ga ko'chsa, o'sha port ham o'tadi.

**Izolyatsiya VLAN** kiritilsa, NAC'da yo'q yangi qurilmalar shu VLAN'ga tushadi. Yoqishdan oldin router, server va
access point'larni NAC'ga qo'shing yoki portini istisno qiling: ular uzilib qayta ulansa, yangi qurilma hisoblanadi.
Trunk, uplink, boshqaruv porti va NAC Console serverining o'z portiga dastur tegmaydi.

> O'zgarishlar switch'ning ishlab turgan konfiguratsiyasiga yoziladi, `write memory` qilinmaydi. Switch qayta yonsa,
> dastur portlarni qurilmalar ulangani sari yana o'z VLAN'iga qo'yadi.

**Qurilma turini aniqroq bilish (ixtiyoriy).** Kompyuterlar turgan VLAN interfeysida DHCP so'rovining nusxasini
serverga yuboring. Server faqat o'qiydi, IP bermaydi, shuning uchun hozirgi DHCP server manzili ham qolsin:

```
interface Vlan10
 ip helper-address 192.0.2.5      ! hozirgi DHCP server
 ip helper-address 192.0.2.10     ! NAC Console
```

Huawei'da: `dhcp select relay`, `dhcp relay server-ip 192.0.2.5`, `dhcp relay server-ip 192.0.2.10`.

---

### 7.6 Mehmonlar uchun kirish

Ishlashi uchun kerak:

1. Switch'da NAC yoqilgan va **izolyatsiya VLAN** berilgan (7.5). Yangi qurilma avval shu VLAN'ga tushadi.
2. Izolyatsiya VLAN'idan faqat DHCP, DNS va NAC Console'ga (TCP 80) yo'l ochiq bo'lsin. Orada NAT bo'lmasin:
   dastur mehmon qurilmasini IP manzilidan taniydi.
3. Dastur mehmonning IP'sini bilishi kerak: izolyatsiya VLAN'ining gateway'i shu dasturga qo'shilgan L3 switch bo'lsin,
   yoki 7.5 dagi kabi DHCP so'rovining nusxasi NAC Console'ga yuborilsin (`ip helper-address`).
4. Mehmon VLAN'i internetga chiqsin, ichki tarmoqqa esa yo'l bo'lmasin (router yoki firewall'da).

**Mehmonlar → Kod yaratish**. Mehmon `http://SERVER_IP/guest` ni ochib kodni yozadi. Sahifa telefonda o'zi ochilib chiqmaydi:
manzilni kod bilan birga bering yoki uni QR qilib devorga yopishtiring. Vaqt tugasa, qurilma o'zi izolyatsiyaga qaytadi.

---

### 7.7 Panelga Active Directory / LDAP bilan kirish (ixtiyoriy)

`backend/.env` ga yozing (qiymatlar namuna):

```
LDAP_URL=ldaps://dc1.example.local
LDAP_BIND_DN=cn=nac-reader,ou=services,dc=example,dc=local
LDAP_BIND_PASSWORD='xizmat hisobi paroli'
LDAP_BASE_DN=dc=example,dc=local
LDAP_USER_FILTER=(&(objectClass=person)(sAMAccountName={username}))
LDAP_GROUP_ROLES=ADMIN=cn=nac-admins,ou=groups,dc=example,dc=local; OPERATOR=cn=nac-ops,ou=groups,dc=example,dc=local
```

Keyin `sudo bash deploy/install.sh` va panelda **Foydalanuvchilar → Aloqani tekshirish**.

- Xizmat hisobiga faqat o'qish huquqi yetadi. Hech bir guruhga kirmagan xodim panelga kira olmaydi.
- Rollar: `ADMIN`, `NETWORK_ADMIN`, `OPERATOR`, `AUDITOR`, `READ_ONLY`. Bir nechta guruhda bo'lsa, kuchlisi olinadi.
- Rol har kirishda guruhdan yangilanadi. Xodim ishdan ketsa, uni panelda ham nofaol qiling: ochiq sessiya darhol yopiladi.
- Server sertifikati tekshiriladi. Ichki CA bo'lsa, uni `backend/certs/ca.pem` ga qo'ying va `LDAP_CA_FILE=/certs/ca.pem` yozing.
- OpenLDAP uchun filtr: `(&(objectClass=person)(uid={username}))`.
- `install.sh` yaratgan mahalliy `admin` LDAP server o'chib qolsa ham ishlaydi.

---

### 7.8 Switch CLI'siga panel hisobi bilan kirish (TACACS+)

Xodimlar switch'ga SSH orqali panel (yoki LDAP) login-paroli bilan kiradi. `ADMIN` va `NETWORK_ADMIN` hamma buyruqni yoza
oladi, qolgan rollar faqat ko'rish buyruqlarini. Yozilgan har buyruq **Audit jurnali** ga tushadi (`tacacs.command`).

> **Avval shuni qiling, aks holda panel switch'ga kira olmay qoladi.** Panel switch'ga kiradigan login (Credentiallar
> bo'limidagisi) endi TACACS+ da tekshiriladi. **Foydalanuvchilar** da aynan shu login va parol bilan, `NETWORK_ADMIN`
> rolida foydalanuvchi yarating. Unga ikki bosqichli kirishni yoqmang.

Kalit: `sudo grep TACACS_ /opt/nac_console/backend/.env`. Switch panelda ro'yxatda bo'lishi va so'rovni o'sha IP'dan yuborishi shart.

**Cisco IOS.** Ochiq seansni yopmang: ikkinchi oynada kirib ko'rganingizdan keyingina yoping.

```
aaa new-model
tacacs server NAC
 address ipv4 192.0.2.10
 key KALIT
aaa group server tacacs+ NAC-T
 server name NAC
 ip tacacs source-interface Vlan99
aaa authentication login default group NAC-T local
aaa authorization exec default group NAC-T local if-authenticated
aaa authorization commands 1 default group NAC-T if-authenticated
aaa authorization commands 15 default group NAC-T if-authenticated
aaa accounting commands 1 default start-stop group NAC-T
aaa accounting commands 15 default start-stop group NAC-T
```

`Vlan99` o'rniga switch'ning boshqaruv interfeysini yozing. Oxiridagi `local` server o'chib qolganda switch'dagi mahalliy
hisob bilan kirish uchun: uni o'chirmang. Ikki bosqichli kirish yoqilgan xodim parolning ortidan 6 xonali kodni ham
qo'shib yozadi (`parol123456`). `.env` da `TACACS_PORT=4949` bo'lsa, `address` dan keyin `port 4949` qo'shing.

Huawei'da shu protokol `hwtacacs-server template` orqali sozlanadi. Haqiqiy Huawei va Cisco'da hali sinalmagan.

---

## 8. Foydalanuvchilar va qurilmalar

### 8.1 Login-parol bilan kiruvchilar (802.1X)

```bash
cd /opt/nac_console
sudo ./deploy/radius-user.sh add ali      # parolni so'raydi, bo'sh qoldirilsa o'zi yaratadi
sudo ./deploy/radius-user.sh list
sudo ./deploy/radius-user.sh del ali
```

Har safar FreeRADIUS bir necha soniyaga qayta ishga tushadi.
Parollar serverda `deploy/state/radius/users` faylida ochiq matnda turadi (faqat root o'qiydi): PEAP-MSCHAPv2 shuni talab qiladi.

### 8.2 Qaysi VLAN'ga tushishi

To'g'ri login-parol tarmoqqa **kirishni** tasdiqlaydi, VLAN'ni esa **NAC Console siyosati** tanlaydi.
Yangi qurilma birinchi marta karantinga (999) tushadi:

1. **Endpointlar** da MAC manzilini toping.
2. **Ro'yxatdan o'tgan** deb belgilang: keyingi ulanishda VLAN 10. Mehmon bo'lsa guruhini `guest` qiling: VLAN 20.
3. **Sessiyalar** da qayta tekshirishni bosing yoki kabelni qayta ulang.

Printer va kameralar (MAB) uchun login kerak emas, faqat MAC'ni ro'yxatdan o'tkazing.

### 8.3 Windows kompyuterni ulash

1. Serverdagi `deploy/state/radius/certs/ca.pem` ni kompyuterga `nac-ca.crt` nomi bilan ko'chiring.
2. Faylni oching → **Install Certificate** → **Local Machine** → **Trusted Root Certification Authorities**.
3. `services.msc` da **Wired AutoConfig** xizmatini yoqing (Automatic).
4. Ethernet adapteri → **Properties → Authentication** → *Enable IEEE 802.1X*, usul: **PEAP**.
5. **Settings:** *Verify the server's identity* yoqilgan, server nomi `radius.nac.local`, CA: *NAC Console RADIUS CA*.
   Ichki usul **EAP-MSCHAP v2**; domen bo'lmasa "Automatically use my Windows logon" ni o'chiring.

`ca-private/ca.key` ni **hech kimga bermang**. Kompyuterga faqat `ca.pem` kerak.

### 8.4 Parolsiz kirish: sertifikat (EAP-TLS)

```bash
cd /opt/nac_console
sudo ./deploy/radius-cert.sh add ali-laptop       # .p12 fayl va uning paroli
sudo ./deploy/radius-cert.sh list
sudo ./deploy/radius-cert.sh revoke ali-laptop    # qurilma yo'qolsa
```

1. `.p12` faylni kompyuter yoki telefonga xavfsiz yo'l bilan ko'chiring, parolini kiritib o'rnating.
2. Windows'da 8.3 dagi qadamlar, faqat usul: **Smart Card or other certificate**.
3. Foydalanuvchi nomi so'ralsa, sertifikat nomini yozing (`ali-laptop`): boshqa nom rad etiladi.
4. Serverdagi `.p12` faylni o'chiring: `sudo rm deploy/state/radius/clients/ali-laptop.p12`.

Sertifikat 365 kun amal qiladi. CA kaliti faqat serverda, root'da turadi, shuning uchun bu ish paneldan emas, buyruq bilan qilinadi.

---

## 9. Tekshirish

| # | Nima | Qanday | Kutilgan natija |
|---|---|---|---|
| 1 | Xizmatlar | `sudo docker compose ps` | hammasi `Up`, `unhealthy` yo'q |
| 2 | SSH | panelda **Ulanishni tekshirish** | ONLINE |
| 3 | SNMP | qurilma → monitoring, 1-2 daqiqadan keyin | CPU, port grafiklari |
| 4 | 802.1X | test portga kompyuter ulang | switch'da `Authorized` |
| 5 | VLAN | `show vlan brief` / `display vlan` | port 10, 20 yoki 999 da |
| 6 | Sessiya | panelda **Sessiyalar** | qurilma ko'rinadi |
| 7 | CoA | sessiyani uzing | `ACK`, switch'da sessiya yo'qoladi |

Switch tomonda:

```text
! Cisco
show authentication sessions interface GigabitEthernet0/1 details
show dot1x all summary
show aaa servers

# Huawei
display access-user
display radius-server configuration template nac
display dot1x
```

FreeRADIUS jurnali: `sudo docker compose logs -f freeradius`.

---

## 10. Aloqa uzilsa dastur qachon sezadi

| Hodisa | Seziladigan vaqt | Qanday |
|---|---|---|
| Switch o'chdi yoki tarmoq uzildi | taxminan **5 soniya** | har soniyada ping, 3 marta javobsiz |
| Switch qaytdi | SSH ochilgandan keyin **1 soniyacha** | SSH porti tekshiriladi |
| Port uzildi yoki ulandi | **1 soniyadan kam** (trap sozlangan bo'lsa) | switch o'zi xabar beradi |
| Xuddi shu, trapsiz | 60 soniyagacha | navbatdagi SNMP so'rovi |

Vaqtlar Cisco IOSvL2 15.2 da o'lchangan. Panel sahifani yangilamasdan o'zgaradi (WebSocket).

- Ping'ga javob bermaydigan switch SSH porti orqali tekshiriladi. SSH jurnalini to'ldirmaslik uchun bu
  15 soniyada bir marta bo'ladi, shuning uchun uzilish 20 soniyagacha seziladi. Ping'ga ruxsat bering.
- SSH band yoki login xato bo'lsa, switch "o'chgan" deb hisoblanmaydi.
- Hech qachon ulanmagan port va administrator o'chirgan port ogohlantirish bermaydi.
- Muammo tugagach ogohlantirish o'zi yopiladi va "RESOLVED" xabari ketadi.

Sozlash (`backend/.env`, keyin `backend` papkasida `sudo docker compose up -d`):

| Kalit | Standart | Vazifasi |
|---|---|---|
| `DEVICE_WATCH_INTERVAL_SECONDS` | 1 | tekshiruv oralig'i |
| `DEVICE_WATCH_FAILURES` | 3 | necha marta javobsiz qolsa, uzilgan hisoblanadi |
| `TRAP_PORT` | 162 | trap qabul qilinadigan UDP port |
| `NAC_SYNC_ENABLED` | true | NAC qurilmalari: switch'larni o'qish va port VLAN'ini almashtirish |
| `NAC_SYNC_INTERVAL_SECONDS` | 15 | NAC yoqilgan switch necha soniyada o'qiladi |
| `NAC_DISCOVER_INTERVAL_SECONDS` | 60 | boshqa switch'lar necha soniyada o'qiladi |
| `DHCP_PORT` | 67 | DHCP nusxalari qabul qilinadigan UDP port |
| `TIMEZONE` | server mintaqasi | siyosatlardagi ish vaqti shu bo'yicha hisoblanadi |
| `JOB_RETENTION_DAYS` | 90 | vazifalar tarixi necha kun saqlanadi |

### 10.1 Xabarlarni email, Telegram yoki webhook'ga yuborish

1. `backend/.env` ga keraklisini yozing va `sudo docker compose up -d` ni bajaring:

```bash
TELEGRAM_BOT_TOKEN=<BOT_TOKEN>
SMTP_HOST=<SMTP_SERVER>
SMTP_USERNAME=<LOGIN>
SMTP_PASSWORD=<PAROL>
SMTP_FROM=nac@example.com
```

2. Kimga yuborishni ko'rsating. Buyruq serverda bajariladi, panel admin paroli so'raladi. Keraksiz kanalni olib tashlang:

```bash
read -rsp "Admin paroli: " P; echo
TOKEN=$(P="$P" python3 -c 'import json,os;print(json.dumps({"username":"admin","password":os.environ["P"]}))' \
  | curl -s -H 'Content-Type: application/json' -d @- http://127.0.0.1:8000/api/v1/auth/login \
  | python3 -c 'import json,sys;print(json.load(sys.stdin)["access_token"])')
curl -s -X PUT http://127.0.0.1:8000/api/v1/settings/alert_channels \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"telegram":{"chat_id":"<CHAT_ID>"},"email":{"to":["admin@example.com"]}}'
```

Server yoki FreeRADIUS o'chsa, `authentication event server dead` qoidasi bilan yangi ulanishlar VLAN 999 ga tushadi.
Ulangan qurilmalar keyingi qayta tekshiruvgacha ishlayveradi.

---

## 11. Muammolar va yechimlar

| Belgi | Sabab | Yechim |
|---|---|---|
| Panel ochilmaydi | xizmat turmagan | `sudo docker compose ps`, keyin `sudo docker compose logs proxy frontend backend` |
| `credential key 'k1' is not valid base64` | `.env.example` to'ldirilmay nusxalangan | `sudo ./deploy/install.sh` ni qayta ishga tushiring |
| `address already in use` | port boshqa dasturda | `sudo ./deploy/install.sh` ni qayta ishga tushiring; qaysi dastur ekanini `sudo ss -lntup` ko'rsatadi |
| `IncompatiblePeer` | switch juda eski SSH algoritmlarini ishlatadi | loyihada `paramiko 4` bor, IOS 15.2 ishlaydi. Baribir chiqsa, switch'da RSA 2048 kalit yarating yoki yangilang |
| `AUTH_FAILED` | login, parol yoki enable xato | switch'ga qo'lda SSH qiling, credential'ni to'g'rilang |
| `host_key_mismatch` | switch almashgan yoki kaliti qayta yaratilgan | sababini bilsangiz, qurilma sahifasida yangi kalitni tasdiqlang |
| Port o'zgarishi kech ko'rinadi | trap kelmayapti | switch'da `show snmp host`, `trap-source` boshqaruv IP'sida ekanini, serverda UDP 162 ochiqligini tekshiring |
| ONLINE, lekin grafik yo'q | SNMP kaliti yoki ACL xato | `show snmp user`, ACL'da server IP'si borligini tekshiring |
| RADIUS javob bermaydi | kalit farqli yoki switch tarmog'i ro'yxatda yo'q | kalitni solishtiring; `sudo ./deploy/install.sh --subnets ...` |
| `test aaa ...` javobsiz (Cisco) | bu buyruq `Message-Authenticator` yubormaydi, FreeRADIUS uni talab qiladi (Blast-RADIUS himoyasi) | kutilgan holat, haqiqiy 802.1X bilan sinang |
| CoA `no reply` | switch 3799 da tinglamayapti | `aaa server radius dynamic-author` ichida `port 3799` |
| Hamma VLAN 999 ga tushadi | qurilma ro'yxatdan o'tmagan | [8.2](#82-qaysi-vlanga-tushishi) |
| Kompyuter sertifikat xatosi beradi | CA o'rnatilmagan | [8.3](#83-windows-kompyuterni-ulash) |
| MAB boshlanmaydi (EVE-NG, IOSvL2) | virtual image'da so'rov yuborilmadi | haqiqiy switch'da sinang |
| Yangi qurilma NAC ro'yxatida yo'q | qurilma hali paket yubormagan, port trunk yoki switch o'qilmayapti | **NAC qurilmalari → Switchlar** da oxirgi o'qish va xatoni ko'ring; kompyuterdan ping yuboring |
| NAC'ga qo'shildi, port VLAN'i o'zgarmadi | switch'da NAC yoqilmagan yoki portga tegib bo'lmaydi | qurilma yonidagi belgi sababini aytadi (trunk, istisno, portda bir nechta qurilma) |
| VLAN berildi, lekin port o'tmadi | VLAN switch'da yaratilmagan | `vlan 10`, `vlan 20`, `vlan 999` |

FreeRADIUS'ni batafsil rejimda ko'rish (jurnalda parollar ko'rinishi mumkin, ish tugagach to'xtating):

```bash
cd /opt/nac_console/backend
sudo docker compose stop freeradius
sudo docker compose run --rm --service-ports --use-aliases freeradius -X     # to'xtatish: Ctrl+C
sudo docker compose up -d freeradius
```

---

## 12. Yangilash, zaxira, o'chirish

**Yangilash**

```bash
cd /opt/nac_console
sudo git pull
sudo ./deploy/install.sh
```

**Zaxira.** Baza, `.env` (kalitlar) va RADIUS sertifikatlari bitta faylga yoziladi:

```bash
cd /opt/nac_console
sudo ./deploy/backup.sh                    # hozir: /var/backups/nac-console, oxirgi 14 tasi saqlanadi
sudo ./deploy/backup.sh --every 1d         # har kuni o'zi
sudo ./deploy/backup.sh --every off        # to'xtatish
```

Faylda hamma parol va kalitlar bor: uni faqat root o'qiydi, begona joyga qo'ymang.

**Tiklash** (shu serverda yoki 2-bo'lim bo'yicha o'rnatilgan yangi serverda):

```bash
sudo ./deploy/restore.sh /var/backups/nac-console/nac-XXXXXXXX-XXXXXX.tar --yes
```

Serverdagi hozirgi baza zaxiradagisi bilan **almashadi**. IP o'zgargan bo'lsa, `--ip` va `--subnets` ni qo'shing.

**To'xtatish va o'chirish**

```bash
cd /opt/nac_console/backend
sudo docker compose stop          # vaqtincha to'xtatish
sudo docker compose down          # konteynerlarni o'chirish, ma'lumot qoladi
sudo docker compose down -v       # DIQQAT: baza bilan birga butunlay o'chiradi
```

**Xavfsizlik bo'yicha eslatmalar**

- Panel hozir **HTTP** da. Ishlab chiqarishda oldiga TLS (HTTPS) qo'ying va `backend/.env` ga `COOKIE_SECURE=true` yozing.
- `backend/.env` va `deploy/state/` git'ga tushmaydi. Ularni hech qayerga yuklamang.
- RADIUS kalitini almashtirsangiz (`RADIUS_SHARED_SECRET`), `install.sh` ni qayta ishga tushiring va **hamma switch'larda** ham almashtiring.
- `paramiko 4` eski switch'lar uchun SHA-1 algoritmlariga ham ruxsat beradi. Yangi switch'lar baribir kuchli algoritmni tanlaydi.

### 12.1 Switch backuplarini boshqa serverga ham yozish (SFTP)

Dastur har yangi konfiguratsiya nusxasini 5 daqiqa ichida boshqa Linux server yoki NAS'ga ham yozadi.
U yerda faqat SFTP huquqi bor alohida foydalanuvchi oching va `backend/.env` ga yozing:

```
BACKUP_SFTP_HOST=192.0.2.20
BACKUP_SFTP_USERNAME=nac-backup
BACKUP_SFTP_PASSWORD='parol'
BACKUP_SFTP_PATH=nac-backups
```

1. `sudo bash deploy/install.sh`, keyin panelda **Backuplar → Hozir nusxalash**.
2. Birinchi safar rad etiladi va server kalitini ko'rsatadi. U haqiqiyligini o'sha serverda tekshiring
   (`ssh-keyscan localhost | ssh-keygen -lf -`) va `.env` ga yozing: `BACKUP_SFTP_FINGERPRINT=SHA256:...`
3. `install.sh` ni qayta ishga tushirib, yana **Hozir nusxalash** ni bosing.

Fayllarda parollar yashirilgan bo'ladi. Switch'ni faqat shu fayldan to'liq tiklash kerak bo'lsa,
`BACKUP_EXPORT_SECRETS=true` yozing: unda o'sha papkani begonalardan himoya qiling.
Bu dastur bazasining zaxirasi emas, 12-bo'limdagi `pg_dump` baribir kerak.

### 12.2 Zaxira server (asosiysi buzilsa)

Ikkinchi serverga dasturni o'rnating (2-bo'lim) va to'xtatib qo'ying: `cd /opt/nac_console/backend && sudo docker compose stop`.

Asosiy serverda (root'ning SSH kaliti zaxira serverda bo'lsin):

```bash
sudo ./deploy/backup.sh --every 15min --to root@192.0.2.21:/var/backups/nac-console
```

Asosiy server ishdan chiqsa, uni tarmoqdan uzing, zaxira serverga **o'sha IP'ni** bering va:

```bash
cd /opt/nac_console
sudo ./deploy/restore.sh "$(ls -1 /var/backups/nac-console/nac-*.tar | tail -1)" --ip SERVER_IP --yes
```

Bu avtomatik almashish emas: o'tkazishni odam boshlaydi va oxirgi nusxadan keyingi o'zgarishlar (15 daqiqagacha) yo'qoladi.
Ikkala serverni bir vaqtda ishlatmang: ikkalasi ham portlarni boshqarishga urinadi.
