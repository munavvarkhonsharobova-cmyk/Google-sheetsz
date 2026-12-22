# Google Sheets Universal CRUD Telegram Bot

`aiogram 3` + `gspread-asyncio` + `aiosqlite` asosida yozilgan, Google Sheets jadvallari bilan to'liq ishlay oladigan, **alohida Admin Panelga** ega zamonaviy asinxron Telegram bot.

## Asosiy imkoniyatlar

### Foydalanuvchilar uchun
- **📋 Varaq (worksheet) tanlash** — bitta Google Spreadsheet ichidagi barcha varaqlarni ko'rish va faol varaqni almashtirish.
- **📄 Sahifalab ko'rish (Pagination)** — qatorlarni tartibli sahifalab ko'rish, yangilash (`🔄`) va har bir qatorni batafsil kartochkada ochish.
- **➕ Dinamik qator qo'shish (FSM)** — 1-qatordagi ustun sarlavhalarini avtomatik o'qiydi va bosqichma-bosqich ma'lumot yig'adi (bo'sh qoldirish va tasdiqlash bosqichi bilan).
- **✏️ Tahrirlash va 🗑 O'chirish** — kerakli ustunni tanlab qiymatni yangilash hamda tasdiqlash orqali qatorni o'chirish.
- **🔍 Tezkor qidirish** — barcha ustunlar bo'yicha katta-kichik harfga sezgir bo'lmagan qidiruv.
- **📥 Eksport** — varaqni formatlangan **Excel (`.xlsx`)** yoki **CSV (`.csv`, UTF-8 BOM)** fayl sifatida yuklab olish.

### Administrator paneli (`/admin` yoki `🛠 Admin panel`)
- **📊 Statistika** — jami foydalanuvchilar, 24 soat ichida faollar, bloklanganlar, audit yozuvlari va varaqlar holati.
- **🔐 Foydalanuvchi huquqlarini boshqarish** — oddiy foydalanuvchilar uchun *Qo'shish*, *Tahrirlash*, *O'chirish*, *Eksport* huquqlarini hamda *Texnik rejim (Maintenance mode)* ni bir bosishda yoqish/o'chirish.
- **👥 Foydalanuvchilarni boshqarish** — sahifalangan ro'yxat va bir bosishda bloklash / blokdan chiqarish.
- **📑 Varaqlarni boshqarish** — yangi varaq (ustun sarlavhalari bilan) yaratish va keraksiz varaqni o'chirish.
- **📜 Audit jurnali** — kim, qachon, qaysi varaqda qanday amal bajarganini ko'rish.
- **📢 Xabar tarqatish (Broadcast)** — barcha faol foydalanuvchilarga xabar yuborish.
- **🔄 Keshni tozalash** — Google Sheets keshini darhol yangilash.

### Ishonchlilik va xavfsizlik
- **TTL kesh + avtomatik tozalash** — Google Sheets API kvotasini tejaydi, yozish/tahrirlash/o'chirishda darhol yangilanadi.
- **Exponential backoff retry** — vaqtinchalik 429 / 5xx Google API xatolarida avtomatik qayta urinadi.
- **Formula injection himoyasi** — oddiy foydalanuvchilar kiritgan `=`, `+`, `-`, `@` bilan boshlanuvchi qiymatlar xavfsiz `RAW` ko'rinishda saqlanadi.
- **Anti-spam (Throttling)** — har bir foydalanuvchi uchun so'rovlar oralig'ini nazorat qiladi.

---

## O'rnatish va sozlash (Bosqichma-bosqich)

### 1. Telegram Bot Token olish
1. Telegram'da `@BotFather` ga kiring va `/newbot` buyrug'ini yuboring.
2. Bot nomi va username'ini kiriting — sizga `BOT_TOKEN` beriladi.
3. O'z Telegram ID ingizni bilish uchun `@userinfobot` ga `/start` bosing (`ADMIN_IDS` uchun kerak bo'ladi).

### 2. Google Cloud Service Account yaratish
1. [Google Cloud Console](https://console.cloud.google.com/) ga kiring va yangi loyiha yarating (yoki mavjudini tanlang).
2. **APIs & Services → Library** bo'limidan quyidagi ikkita API ni yoqing (**Enable**):
   - **Google Sheets API**
   - **Google Drive API**
3. **IAM & Admin → Service Accounts** ga o'ting → **Create Service Account** bosing.
4. Yaratilgan Service Account ustiga bosing → **Keys** tab → **Add Key → Create new key → JSON** ni tanlang.
5. Yuklab olingan JSON faylni loyiha ildiziga `credentials.json` nomi bilan joylashtiring.

### 3. Google Jadvalga ruxsat berish (MUHIM!)
1. `credentials.json` faylini oching va `"client_email"` qiymatini nusxalang (masalan: `bot@my-project.iam.gserviceaccount.com`).
2. O'zingizning Google Sheets jadvalingizni oching, **Share (Ulashish)** tugmasini bosing.
3. Nusxalangan `client_email` manzilini qo'shing va unga **Editor (Tahrirlovchi)** huquqini bering.
4. Brauzer manzil satridan `SPREADSHEET_ID` ni oling:
   `https://docs.google.com/spreadsheets/d/<<BU_YERDAGI_ID>>/edit`
5. Jadvalning **1-qatoriga** ustun sarlavhalarini yozing (masalan: `Ism`, `Telefon`, `Manzil`, `Holat`).

### 4. Muhit o'zgaruvchilarini sozlash (`.env`)
```bash
cp .env.example .env
```
`.env` faylini ochib `BOT_TOKEN`, `ADMIN_IDS` va `SPREADSHEET_ID` qiymatlarini to'ldiring.

### 5. Lokal ishga tushirish
```bash
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt

python -m bot.main
```

### 6. Docker orqali ishga tushirish
```bash
docker compose up -d --build
docker compose logs -f
```

---

## Testlarni ishga tushirish
```bash
pip install -e ".[dev]"
pytest -v
```

## Loyiha tuzilmasi
```text
bot/
├── main.py              # Entrypoint va DI ulanishlari
├── config.py            # Pydantic Settings (.env validatsiya)
├── logging_config.py    # Loglash sozlamalari
├── models/schemas.py    # Tipizatsiyalangan DTO / Dataclass modellari
├── db/repository.py     # Asinxron SQLite (foydalanuvchilar, huquqlar, audit)
├── services/
│   ├── sheets.py        # gspread-asyncio CRUD, TTL kesh, retry
│   └── exporter.py      # CSV va formatlangan XLSX eksport
├── middlewares/         # UserContext (ban/maintenance) va Throttling
├── filters/admin.py     # AdminFilter
├── states/forms.py      # FSM holatlari
├── keyboards/           # Reply, Inline klaviaturalar va CallbackData
├── handlers/            # common, sheets_read, sheets_write, export, admin
└── utils/formatting.py  # HTML escape, pagination, karta formatlash
tests/                   # Avtomatlashtirilgan unit testlar
```
