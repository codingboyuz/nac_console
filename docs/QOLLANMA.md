# NAC Console qo'llanmasi

Panelning har bir bo'limi nima ish bajaradi va undan qanday foydalaniladi.
Rasmlardagi qurilmalar, odamlar va manzillar o'ylab topilgan.

O'rnatish va switch'ni sozlash: [INSTALL.md](../INSTALL.md). Dastur haqida qisqacha: [ABOUT.md](../ABOUT.md).

| Guruh | Bo'limlar |
|---|---|
| Boshlash | [Kirish](#1-kirish) · [Boshqaruv paneli](#2-boshqaruv-paneli) |
| Tarmoq | [Qurilmalar](#3-qurilmalar) · [Switch sahifasi](#4-switch-sahifasi) · [Monitoring](#5-monitoring) · [Ogohlantirishlar](#6-ogohlantirishlar) · [Vazifalar](#7-vazifalar) · [Backuplar](#8-backuplar) · [MAC / ARP qidiruv](#9-mac--arp-qidiruv) · [Discovery](#10-discovery) · [Switch portlar](#21-switch-portlar) |
| Kirish nazorati | [NAC qurilmalari](#20-nac-qurilmalari) · [NAC jurnali](#22-nac-jurnali) · [Endpointlar](#11-endpointlar) · [Sessiyalar](#12-sessiyalar) · [Siyosatlar](#13-siyosatlar) · [RADIUS serverlar](#14-radius-serverlar) |
| Tizim | [Credentiallar](#15-credentiallar) · [Foydalanuvchilar](#16-foydalanuvchilar) · [Audit jurnali](#17-audit-jurnali) |
| Qo'shimcha | [Telefonda](#18-telefonda) · [Ko'p uchraydigan ishlar](#19-kop-uchraydigan-ishlar) |

**Yangi tizimda tartib:** Credentiallar → Qurilmalar → RADIUS serverlar → Endpointlar.

---

## 1. Kirish

![Kirish sahifasi](rasmlar/01-kirish.png)

Login va parolni kiriting. Birinchi parol serverda `deploy/state/admin.txt` faylida turadi, uni darhol almashtiring:
**Foydalanuvchilar → Parolimni o'zgartirish**.

Muvaffaqiyatsiz urinishlar ham audit jurnaliga yoziladi.

---

## 2. Boshqaruv paneli

![Boshqaruv paneli](rasmlar/02-panel.png)

Tarmoqning umumiy holati. Sarlavhaning o'zi eng muhim gapni aytadi: hammasi joyidami yoki nechta switch bilan aloqa yo'q.

| Qism | Nimani ko'rsatadi |
|---|---|
| Yuqoridagi sonlar | switch'lar, ochiq ogohlantirishlar, ulangan qurilmalar, karantin, bajarilayotgan vazifalar. Ustiga bossangiz, o'sha bo'lim ochiladi |
| Switch'lar | har bir switch old paneli. Muammoli switch birinchi turadi |
| Ochiq ogohlantirishlar | hali hal qilinmagan hodisalar |
| Pastda | CPU va xotira, so'nggi vazifalar, oxirgi amallar |

**Port ranglari:** yashil: ulangan · kulrang: ulanmagan · sariq: administrator o'chirib qo'ygan.
Switch bilan aloqa bo'lmasa, hamma port kulrang va son o'rnida `—` turadi: haqiqiy holat noma'lum.

Yuqoridagi **Jonli** belgisi WebSocket ulanganini bildiradi: o'zgarishlar sahifani yangilamasdan ko'rinadi.
Qidiruv maydoni hamma sahifada qurilma, IP va MAC bo'yicha ishlaydi.

---

## 3. Qurilmalar

![Qurilmalar ro'yxati](rasmlar/03-qurilmalar.png)

Ro'yxatga olingan switch va router'lar. Yuqoridagi sonlarga bossangiz, ro'yxat shu holat bo'yicha saralanadi.

| Holat | Ma'nosi | Nima qilish kerak |
|---|---|---|
| Onlayn | javob beryapti | |
| Aloqa yo'q | ping va SSH porti javobsiz | elektr va kabelni tekshiring |
| Autentifikatsiya xatosi | switch saqlangan login yoki parolni rad etdi | **Credentiallar** da parolni yangilang |
| Texnik xizmatda | tekshiruv va ogohlantirishlar ataylab to'xtatilgan | ish tugagach qaytaring |

### Yangi switch qo'shish

![Yangi qurilma oynasi](rasmlar/04-qurilma-qoshish.png)

1. Avval **Credentiallar** da SSH (`cli`) va SNMPv3 yozuvlarini yarating.
2. **Qurilma qo'shish** ni bosing. Nom, boshqaruv IP va platformani kiriting.
3. CLI va SNMP credential'larni tanlang. SNMP bo'lmasa, holat SSH orqali so'raladi.
4. **Uplink portlar, boshqaruv VLAN va interfeysni** ko'rsating: panel ularni o'chirib qo'yishdan saqlaydi.
5. Saqlang va switch sahifasida **Ulanishni tekshirish** ni bosing.

---

## 4. Switch sahifasi

![Switch sahifasi](rasmlar/05-qurilma.png)

Bitta switch haqida hamma narsa. Yuqorida old panel va asosiy ma'lumotlar, pastda sakkizta yorliq.

**Umumiy** yorlig'ida: ulanishni tekshirish, texnik xizmat rejimi, tahrirlash, o'chirish va joriy metrikalar.

### Interfeyslar

![Interfeyslar](rasmlar/06-interfeyslar.png)

Portlar ro'yxati. Har qatorda uchta tugma: batafsil ma'lumot, portni o'chirish yoki yoqish, sozlash
(access, trunk, hybrid, tavsif, tezlik).

Har qanday o'zgarish shu tartibda o'tadi:

1. **Preview:** switch'ga yuboriladigan buyruqlar ko'rsatiladi, hali hech narsa o'zgarmaydi.
2. **Tasdiq:** xavfli o'zgarishda sabab yozish majburiy.
3. **Bajarish:** oldin konfiguratsiya nusxasi olinadi. Xavfli o'zgarish taymer bilan yuboriladi: aloqa uzilsa, switch o'zi eski holatga qaytadi.

Uplink portni o'chirishga urinsangiz, panel to'xtatadi.

### VLAN

![VLAN jadvali](rasmlar/07-vlan.png)

VLAN'larni ko'rish, yaratish (`100` yoki `100,110-115`), nomini o'zgartirish va o'chirish.
Jadval switch'ning o'zidan o'qiladi.

### Terminal

![Terminal](rasmlar/08-terminal.png)

**Jonli terminal** PuTTY kabi ishlaydi: switchga ochiq SSH sessiya. Har bir bosilgan tugma darhol switchga boradi,
shuning uchun `Tab`, `?`, yo'nalish tugmalari, `--More--` va `Ctrl+C` odatdagidek ishlaydi.

- Matnni belgilab `Ctrl+C` bossangiz nusxa olinadi, `Ctrl+V` qo'yadi. Belgilanmagan bo'lsa, `Ctrl+C` buyruqni to'xtatadi.
- **−** va **+** shrift o'lchamini, yonidagi tugma to'liq ekranni boshqaradi.
- 15 daqiqa hech narsa yozilmasa, sessiya yopiladi. Bitta switchda bir vaqtda 2 ta jonli terminal ochiladi.
- Faqat ADMIN va NETWORK_ADMIN ocha oladi va qurilma SSH orqali ulangan bo'lishi kerak.

Jonli terminalda panel buyruqlarni tekshirmaydi: `reload` yoki uplink'ni o'chirish darhol bajariladi. Sessiya va yozilgan
buyruqlar audit jurnaliga tushadi, parollar yozilmaydi.

**Tekshiruvli buyruqlar** rejimida buyruqni yozing yoki pastdagi tayyor buyruqlardan tanlang. Bu yerda har bir buyruq
uch toifadan biriga tushadi:

| Toifa | Misol | Nima bo'ladi |
|---|---|---|
| Xavfsiz | `display`, `show` | darhol bajariladi |
| Ogohlantirish | oddiy sozlash | bajariladi va belgilanadi |
| Xavfli | `reboot`, boshqaruv VLAN'i yoki uplink'ga tegadigan buyruqlar | tasdiq va sabab so'raladi |

Ruxsat etilmagan buyruq bajarilmaydi. Hammasi audit jurnaliga yoziladi.

### Backup / Drift

![Qurilma nusxalari](rasmlar/09-qurilma-backup.png)

**Hozir backup olish** joriy konfiguratsiyani saqlaydi. **Driftni tekshirish** hozirgi konfiguratsiyani ishonchli
nusxa bilan solishtiradi va paneldan tashqarida qilingan o'zgarishni topadi.

### Monitoring

![Qurilma grafiklari](rasmlar/10-qurilma-grafik.png)

CPU, xotira, harorat va port yuklamasi grafiklari. Davrni tanlang. Bitta port uchun uning nomini kiriting.

### STP / Marshrutlash

![STP va marshrutlar](rasmlar/11-marshrutlash.png)

Spanning Tree holati (petlya ehtimoli bo'lsa ogohlantiradi), marshrutlar jadvali, OSPF va BGP qo'shnilari.
STP sozlash va statik marshrut qo'shish ham shu yerda.

### SSH kalitlar

Birinchi ulanishda switch'ning SSH kaliti eslab qolinadi. Keyin kalit o'zgarsa, ulanish **bloklanadi**.
Switch almashtirilgan bo'lsa, yangi kalitni shu yerda tasdiqlang. Sababini bilmasangiz, tasdiqlamang.

---

## 5. Monitoring

![Monitoring](rasmlar/12-monitoring.png)

**Jonli metrikalar:** hamma switch'ning oxirgi CPU, xotira va harorat qiymatlari. Yuqori qiymat rangli chiqadi.

**Anomaliyalar:** takroriy IP, bir portdan ikkinchisiga sakrayotgan MAC, ARP va DHCP nomuvofiqligi.
Ular ko'pincha petlya yoki noto'g'ri sozlangan qurilma belgisi.

CPU va xotira har 30 soniyada, portlar har 60 soniyada so'raladi. Trap sozlangan switch'da port o'zgarishi darhol keladi.

---

## 6. Ogohlantirishlar

![Ogohlantirishlar](rasmlar/13-ogohlantirishlar.png)

| Holat | Ma'nosi |
|---|---|
| Ochiq | muammo davom etmoqda |
| Tasdiqlangan | kimdir ko'rdi va shug'ullanmoqda (✓ tugmasi) |
| Hal qilingan | sabab yo'qoldi yoki qo'lda yopildi (✓✓ tugmasi) |

Muammo tugasa, ogohlantirish **o'zi yopiladi** va xabar olgan kanallarga "RESOLVED" xabari boradi.
Hech qachon ishlatilmagan bo'sh port va administrator o'chirgan port ogohlantirish bermaydi.

### Qoidalar

![Ogohlantirish qoidalari](rasmlar/14-qoidalar.png)

Qaysi metrika qaysi chegaradan oshsa va qancha davom etsa, hodisa ochilishini belgilaydi.
Masalan `cpu gt 85 (120s)`: CPU 2 daqiqa davomida 85% dan yuqori. Qoidani o'chirsangiz, uning ochiq ogohlantirishlari ham yopiladi.

Email, Telegram va webhook'ni ulash: [INSTALL.md, 10-bo'lim](../INSTALL.md#10-aloqa-uzilsa-dastur-qachon-sezadi).

---

## 7. Vazifalar

![Vazifalar](rasmlar/15-vazifalar.png)

Bir nechta switch'da bajariladigan amallar: VLAN qo'shish, nusxa olish, MAC jadvalini yig'ish, konfiguratsiyani saqlash.

1. **Yangi vazifa** ni bosing, turini va switch'larni tanlang.
2. Avval **dry-run** bilan ishga tushiring: buyruqlar tayyorlanadi, lekin yuborilmaydi.
3. Natijani ko'rib, tasdiqlang.

Avtomatik so'rovlar ro'yxatni to'ldirmasligi uchun yashirilgan. Ko'rish uchun **Davriy so'rovlar ham** ni belgilang.

![Vazifa natijasi](rasmlar/16-vazifa.png)

Vazifa ichida har bir switch natijasi alohida ko'rinadi. **Qisman** holati ba'zi switch'larda bajarilmaganini bildiradi, sababi switch nomi ostida yoziladi.

---

## 8. Backuplar

![Backuplar](rasmlar/17-backuplar.png)

Hamma switch konfiguratsiyasining nusxalari. Nusxa har kuni o'zi olinadi, har bir o'zgarishdan oldin ham saqlanadi.

- Vaqtiga bossangiz, konfiguratsiya ochiladi. Parollar yashirilgan holda ko'rinadi.
- **Taqqoslash:** ikki nusxa orasidagi farq.
- **Known-good:** ishonchli nusxa belgisi. Drift shu nusxaga nisbatan tekshiriladi.
- **Tiklash:** avval farqni ko'rsatadi, keyin tasdiq so'raydi.

---

## 9. MAC / ARP qidiruv

![MAC joylashuvi](rasmlar/18-mac.png)

Qurilma qaysi switch'ning qaysi portiga ulanganini topadi.

1. MAC manzilni kiriting (har qanday yozuvda) yoki VLAN va port bo'yicha qidiring.
2. Joylashuv belgisini bosing: `edge port` qurilma aynan shu portga ulanganini bildiradi.
3. IP ma'lum, MAC noma'lum bo'lsa, **ARP** yorlig'idan foydalaning.

**Blackhole** tugmasi shu MAC trafigini switch'da to'xtatadi. Jadval 15 daqiqada bir yangilanadi, darhol kerak bo'lsa qurilmani tanlab **Hozir yig'ish** ni bosing.

---

## 10. Discovery

![Discovery](rasmlar/19-discovery.png)

Tarmoqdagi switch'larni o'zi qidiradi: ping, keyin SNMP, keyin SSH.

1. Tarmoqni kiriting, masalan `192.0.2.0/27`. Faqat serverda ruxsat etilgan tarmoqlar qabul qilinadi (`DISCOVERY_ALLOWED_SUBNETS`).
2. SNMP credential'ni belgilang: model va nom ham aniqlanadi.
3. Topilganlardan keraklisini inventarga qo'shing. O'zidan o'zi hech narsa qo'shilmaydi.

---

## 11. Endpointlar

![Endpointlar](rasmlar/20-endpointlar.png)

Tarmoqqa ulangan kompyuter, telefon, printer va kameralar: kim, qaysi portda, qaysi VLAN'da.
Qurilma turi MAC, DHCP va boshqa belgilar bo'yicha taxmin qilinadi.

| Holat | Ma'nosi |
|---|---|
| Ruxsat berilgan | siyosat ruxsat bergan |
| Karantinda | notanish qurilma, faqat karantin VLAN'i |
| Bloklangan | qo'lda bloklangan, tarmoqqa kira olmaydi |

### Qurilmaga ruxsat berish

![Endpoint oynasi](rasmlar/21-endpoint.png)

1. MAC manzilga bosing.
2. **Ro'yxatdan o'tgan** ni belgilang. Mehmon uchun buning o'rniga guruhga `guest` yozing.
3. Saqlang.
4. **Sessiyalar** da qayta tekshirishni bosing yoki kabelni qayta ulang: yangi VLAN shunda beriladi.

**Bloklash** tugmasi qurilmani keyingi tekshiruvda rad etadi.

---

## 12. Sessiyalar

![Sessiyalar](rasmlar/22-sessiyalar.png)

Hozir tarmoqda bo'lganlar: foydalanuvchi, switch va port, IP, VLAN, trafik, boshlangan vaqt.

- **Qayta tekshirish** (aylana belgisi): qurilma uzilmasdan siyosatdan qayta o'tadi.
- **Uzish** (qizil): sessiya darhol tugatiladi.

Ikkalasi ham CoA orqali ishlaydi, switch'da CoA yoqilgan bo'lishi kerak. Tarixni ko'rish uchun **Faqat faol** belgisini olib tashlang.

---

## 13. Siyosatlar

![Siyosatlar](rasmlar/23-siyosatlar.png)

Qaysi qurilma qaysi VLAN'ga tushishini belgilaydi. Yuqoridan pastga tekshiriladi, **birinchi mos kelgani** qo'llanadi.
Oxirgi `default-quarantine` siyosatini o'chirib bo'lmaydi: hech biriga mos kelmagan qurilma karantinga tushadi.

| Shart | Natija |
|---|---|
| ro'yxatdan o'tgan MAC, endpoint yoki AD guruhi, qurilma turi, ish vaqti, bir nechta shart birga | VLAN berish, ruxsat, mehmon, karantin, rad etish |

Ish vaqti serverning mahalliy vaqti bo'yicha hisoblanadi (`TIMEZONE`). Har bir o'zgarish yangi versiya bo'lib saqlanadi.

### Simulyatsiya

![Siyosat simulyatsiyasi](rasmlar/24-simulyatsiya.png)

Siyosatni haqiqiy qurilmaga tegmasdan sinash: MAC'ni kiriting, **Hisoblash** ni bosing. Qaysi siyosat ishlagani va
qaysi VLAN berilishi ko'rinadi. Har bir o'zgarishdan keyin shunday tekshiring.

---

## 14. RADIUS serverlar

![RADIUS serverlar](rasmlar/25-radius.png)

Switch'lar murojaat qiladigan RADIUS serverlar. O'rnatuvchi `nac-freeradius` ni o'zi qo'shadi.

**Switch provisioning** 802.1X buyruqlarini tayyorlaydi:

1. Switch, RADIUS server va rejimni tanlang.
2. Faqat **access portlarni** yozing. Uplink'lar avtomatik chiqarib tashlanadi.
3. **Preview** bilan buyruqlarni ko'ring, keyin **Job orqali joylash** ni bosing.

Avval bitta test portda sinang.

---

## 15. Credentiallar

![Credentiallar](rasmlar/26-credentiallar.png)

Switch'larga kirish uchun login, parol va SNMP kalitlari. Shifrlangan holda saqlanadi va **hech qachon qayta ko'rsatilmaydi**, faqat yangisiga almashtiriladi.

| Tur | Nima uchun |
|---|---|
| `cli` | SSH yoki Telnet |
| `snmp_v3` | kuzatuv, tavsiya etiladi |
| `snmp_v2c` | eski switch'lar, shifrlanmaydi |
| `omada_api` | TP-Link Omada Controller |

**Qurilma guruhlari** foydalanuvchiga faqat o'z filiali switch'larini ko'rsatish uchun kerak.

---

## 16. Foydalanuvchilar

![Foydalanuvchilar](rasmlar/27-foydalanuvchilar.png)

| Rol | Nima qila oladi |
|---|---|
| Administrator | hammasi, shu jumladan foydalanuvchilar va tizim sozlamalari |
| Tarmoq administratori | switch, credential, siyosat, RADIUS, xavfli buyruqlar, tiklash |
| Operator | oddiy sozlash, nusxa olish, vazifalar, ogohlantirishni tasdiqlash, endpoint'lar |
| Auditor | faqat ko'rish va audit jurnali |
| Faqat o'qish | faqat ko'rish |

**Guruh scope** belgilansa, foydalanuvchi faqat o'sha guruhdagi switch'larni va ularning ogohlantirishlarini ko'radi.
Ishdan ketgan xodimni o'chirish o'rniga deaktivatsiya qilinadi: jurnaldagi yozuvlari saqlanadi.

---

## 17. Audit jurnali

![Audit jurnali](rasmlar/28-audit.png)

Kim, qachon, qayerdan, nima qildi va natijasi qanday bo'ldi. Yozuvni o'zgartirib yoki o'chirib bo'lmaydi.

Operatsiya bo'yicha qidiring: `auth.login`, `vlan.create`, `interface.shutdown`. Rad etilganlarni alohida ko'rish mumkin.

---

## 18. Telefonda

![Telefon ko'rinishi](rasmlar/29-telefon.png)

Panel telefon va planshetda ham to'liq ishlaydi. Asosiy bo'limlar pastki qatorda, qolganlari **Menyu** da.
Jadvallar kartochka bo'lib chiqadi, port panelini yon tomonga suring.

---

## 19. Ko'p uchraydigan ishlar

| Vazifa | Yo'l |
|---|---|
| Yangi kompyuterga ruxsat berish | Endpointlar → MAC → Ro'yxatdan o'tgan → Sessiyalar → qayta tekshirish |
| Begona qurilmani uzish | Endpointlar → MAC → Bloklash, keyin Sessiyalar → Uzish |
| Qurilma qaysi portda | MAC / ARP qidiruv → joylashuv belgisi |
| Hamma switch'ga VLAN qo'shish | Vazifalar → Yangi vazifa → `vlan.create` → dry-run → tasdiqlash |
| Switch almashtirildi | Qurilmalar → switch → SSH kalitlar → yangi kalitni tasdiqlash |
| Rejali ish oldidan | switch → Umumiy → Texnik xizmat rejimi |
| Switch paroli o'zgardi | Credentiallar → kalit belgisi → yangi parol → Ulanishni tekshirish |
| "Kim o'chirdi?" | Audit jurnali → `interface.shutdown` |

Muammo chiqsa: [INSTALL.md, 11-bo'lim](../INSTALL.md#11-muammolar-va-yechimlar).

---

## 20. NAC qurilmalari

![NAC qurilmalari](rasmlar/30-nac-qurilmalar.png)

Switch nechta bo'lishidan qat'i nazar, qurilma shu yerdan topiladi va o'z VLAN'iga qo'yiladi.

| Bo'lim | Nima bor |
|---|---|
| NAC'dagilar | qo'shilgan qurilmalar: qaysi switch va portda, VLAN'i, port holati. Qatorni bossangiz tahrirlash, bloklash, olib tashlash |
| Yangi ulanganlar | hali qo'shilmaganlar. Vaqtinchalik ro'yxat: qo'shilsa yoki switch'dan uzilsa, o'chadi |
| Switchlar | NAC qaysi switch'da ishlashi, izolyatsiya VLAN'i, tegilmaydigan portlar |
| Avtomatik qoidalar | mos kelgan yangi qurilma NAC'ga o'zi qo'shiladi |

### Qurilma qo'shish

![NAC'ga qo'shish](rasmlar/31-nac-qoshish.png)

1. **Qo'shish** ni bosing.
2. MAC'ning bir qismini yozing: oxirgi 4 belgi `3a7f`, boshi bir xil bo'lganlarning hammasi `5000*`, o'rtasi ixtiyoriy `50*7f`.
3. Topilganlar belgilanadi. Keraksizining belgisini oling.
4. VLAN'ni yozing va **NAC'ga qo'shish** ni bosing.

"Keyin ulanadigan ... qurilmalar ham o'zi qo'shilsin" belgilansa, shu MAC qismi uchun avtomatik qoida yaratiladi.
Hozir ulanmagan qurilmani qo'shish uchun MAC'ni to'liq yozing.

### Port nega ko'chmadi

Qurilma yonidagi belgi sababni aytadi: trunk port, istisno port, portda turli VLAN'li bir nechta qurilma, switch
xatosi. Sichqonchani belgi ustiga olib boring yoki qurilmani oching. **Switchlar → Hozir tekshirish** kutmasdan
qayta urinadi.

---

## 21. Switch portlar

![Switch portlar](rasmlar/32-switch-portlar.png)

Har portda nima turgani: Windows, Linux, Android, Apple, printer, kamera, telefon belgisi yoki aniqlanmagan
bo'lsa "?". Portni bossangiz MAC, IP, VLAN chiqadi va qurilmani shu yerdan NAC'ga qo'shish mumkin.

**Guruh yaratish**: switch'larni qavat yoki bino bo'yicha ajrating (masalan, "1-qavat"). Bitta switch bir nechta
guruhda bo'lishi mumkin. Guruhni o'chirish switch'ni o'chirmaydi.

---

## 22. NAC jurnali

Qurilmani kim qo'shgani, dastur qaysi portni qaysi VLAN'ga ko'chirgani, RADIUS nima javob bergani.
"Dastur" deb yozilganlari avtomatik bajarilgan. Yozuvlarni o'chirib bo'lmaydi.

---

## 23. Tarmoq xaritasi

![Tarmoq xaritasi](rasmlar/33-tarmoq-xaritasi.png)

Switch'lar bir-biriga qaysi port orqali ulanganini ko'rsatadi. LLDP va CDP ma'lumotidan o'zi chiziladi.

- Yashil chiziq: port ishlayapti. Qizil: uzilgan. Punktir chiziq: LLDP/CDP yo'q, MAC jadvalidan taxmin qilingan.
- Punktir ramka: dasturga qo'shilmagan qurilma (router, access point).
- Qurilmani bossangiz ma'lumoti chiqadi, sichqoncha bilan sursangiz joyi shu brauzerda saqlanadi.
- **Yangilash** switch'lardan darhol qayta so'raydi. O'zi 5 daqiqada bir yangilanadi.

Xarita bo'sh bo'lsa, switch'da LLDP'ni yoqing: Cisco'da `lldp run`, Huawei'da `lldp enable`.
Cisco'da CDP odatda yoqilgan bo'ladi.

---

## 24. Ikki bosqichli kirish

**Foydalanuvchilar → Ikki bosqichli kirish**: parolni yozing, QR kodni telefondagi ilova bilan skanerlang
(Google Authenticator, Microsoft Authenticator, Aegis) va ilovadagi kodni kiriting. Keyin har kirishda paroldan so'ng kod so'raladi.

Oxirida chiqqan 8 ta zaxira kodni saqlab qo'ying: telefon yo'qolsa, har biri bir marta ishlaydi. Ular ham yo'qolsa,
administrator foydalanuvchi qatoridagi qalqon belgisi bilan ikkinchi bosqichni bekor qiladi.
Kod qabul qilinmasa, telefon va server soatini tekshiring.

---

## 25. Hisobotlar

![Hisobotlar](rasmlar/34-hisobotlar.png)

Uzilishlar va ishlash vaqti, o'zgarishlar, switch'lar ro'yxati, portlar bandligi, NAC qurilmalari, backuplar holati.
Birinchi ikkitasida davrni tanlang. **CSV** Excel'da ochiladi, **Chop etish / PDF** oynasida "PDF sifatida saqlash" ni tanlasangiz fayl bo'ladi.

---

## 26. Backuplarning tashqi nusxasi

**Backuplar** sahifasining tepasida: nusxalar qaysi serverga yozilayotgani, oxirgi urinish va xato.
Yoqish: [INSTALL.md, 12.1-bo'lim](../INSTALL.md#121-switch-backuplarini-boshqa-serverga-ham-yozish-sftp).

---

## 27. Mehmonlar

![Mehmonlar](rasmlar/35-mehmonlar.png)

1. **Kod yaratish**: mehmon VLAN'i, necha soat, nechta qurilma.
2. Kodni va `http://SERVER_IP/guest` manzilini mehmonga bering. Kod faqat bir marta ko'rsatiladi.
3. Mehmon ismi va kodni yozadi, qurilmasi mehmon VLAN'iga o'tadi.

Vaqt tugasa, kirish o'zi yopiladi. Oldinroq yopish uchun **Tugatish** ni bosing. Tarmoq tayyorgarligi: [INSTALL.md, 7.6](../INSTALL.md#76-mehmonlar-uchun-kirish).
