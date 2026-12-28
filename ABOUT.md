# NAC Console haqida

NAC Console tarmoqdagi switch'larni bitta paneldan boshqaradi va tarmoqqa **kim ulanishini** nazorat qiladi.
Huawei, Cisco va TP-Link switch'lari bilan ishlaydi.

![Boshqaruv paneli](docs/rasmlar/02-panel.png)

| Hujjat | Nima uchun |
|---|---|
| **[INSTALL.md](INSTALL.md)** | serverga o'rnatish, switch buyruqlari, tekshirish |
| **[docs/QOLLANMA.md](docs/QOLLANMA.md)** | panelning har bir bo'limi, rasmlar bilan |
| [README.md](README.md) | dasturchilar uchun: kod tuzilishi, lokal ishga tushirish |

## Qanday vazifani hal qiladi

| Muammo | Yechim |
|---|---|
| Begona noutbuk rozetkaga ulansa, ichki tarmoqqa tushib qoladi | 802.1X yoki MAC bo'yicha tekshiriladi, notanish qurilma karantin VLAN'iga tushadi |
| Switch o'chganini foydalanuvchi qo'ng'irog'idan bilasiz | uzilish odatda 5 soniyada panelda ko'rinadi, xabar email, Telegram yoki webhook orqali boradi |
| Har switch'ga alohida kirib VLAN qo'shish kerak | bitta vazifa ko'p switch'da bajariladi, natija har biri uchun alohida ko'rinadi |
| Noto'g'ri buyruqdan keyin switch bilan aloqa uziladi | o'zgarishdan oldin nusxa olinadi, xavfli o'zgarish taymer bilan yuboriladi va o'zi qaytadi |
| Kim nimani o'zgartirganini bilib bo'lmaydi | har bir amal o'chirib bo'lmaydigan audit jurnaliga yoziladi |
| MAC manzil qaysi portda ekanini izlash kerak | qidiruv switch va portni ko'rsatadi |

## Imkoniyatlar

**Switch'larni boshqarish.** Inventar, portlar holati (old panel ko'rinishida), VLAN, trunk, STP, marshrutlar,
xavfsiz terminal, konfiguratsiya nusxalari va ularni taqqoslash.

**Kuzatuv.** CPU, xotira, harorat, portlar yuklamasi. Holat sahifani yangilamasdan, WebSocket orqali o'zgaradi.

**Kirish nazorati (NAC).** FreeRADIUS bilan 802.1X va MAB, siyosatlar, mehmon va karantin VLAN'lari,
sessiyani masofadan uzish (CoA).

**Xavfsizlik.** 5 ta rol, qurilma guruhlari bo'yicha cheklov, shifrlangan parollar (AES-256-GCM), SSH kalitini
eslab qolish, xavfli buyruqlar uchun alohida tasdiq.

## Qanday ishlaydi

```mermaid
flowchart LR
  B[Brauzer] <-->|sahifa va WebSocket| P[NAC Console]
  P <-->|SSH: sozlash| S[Switch]
  P <-->|SNMP: holat| S
  S -->|trap: port o'zgardi| P
  K[Kompyuter] -->|802.1X yoki MAB| S
  S <-->|RADIUS| F[FreeRADIUS]
  F <-->|qaysi VLAN?| P
```

| Qism | Vazifasi |
|---|---|
| `frontend` | veb-panel (Next.js) |
| `backend` | API, WebSocket, uzilishni kuzatish, trap qabul qilish (FastAPI) |
| `worker`, `beat` | switch'lardagi vazifalar va jadval bo'yicha so'rovlar (Celery) |
| `freeradius` | switch'lardan kelgan RADIUS so'rovlarini qabul qiladi |
| `postgres`, `redis` | ma'lumotlar bazasi, navbat va jonli xabarlar |

## Switch'dan xabar qancha vaqtda keladi

Cisco IOSvL2 15.2 virtual switch'ida o'lchangan:

| Hodisa | Vaqt | Qanday aniqlanadi |
|---|---|---|
| Port uzildi yoki ulandi | taxminan 0,5 soniya | switch o'zi trap yuboradi |
| Switch o'chdi | taxminan 5 soniya | har soniyada tekshiruv, 3 marta javobsiz qolsa |
| Switch qaytdi | SSH ochilgandan keyin 1 soniyacha | SSH porti tekshiriladi |

Trap sozlanmagan switch'da port o'zgarishi navbatdagi so'rovda, ya'ni 60 soniyagacha ko'rinadi.

## Chegaralar

- Haqiqiy sinov faqat **Cisco IOSvL2 15.2** da o'tkazilgan, MAB o'sha virtual image'da ishlamadi.
  Huawei, TP-Link va boshqa platformalar emulyatorda tekshirilgan: avval bitta test switch'da sinang.
- Panel standart holatda **HTTP** da ishlaydi. Ishlab chiqarishda oldiga HTTPS qo'ying.
- Faqat o'zingiz boshqarishga vakolatli tarmoqda foydalaning.
