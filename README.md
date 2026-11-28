# Sistem Inventaris Alat BMKG

Aplikasi web untuk mengelola inventaris peralatan operasional BMKG (Badan Meteorologi, Klimatologi,
dan Geofisika): pencatatan unit dan barang fisik, peminjaman, pengembalian, pelimpahan ke UPT,
pemeliharaan, dokumen PDF, pengingat email, dan log aktivitas.

| Dokumen | Isi |
|---|---|
| README.md | Pemasangan, menjalankan, dan ringkasan pengujian (berkas ini) |
| [TESTING.md](TESTING.md) | Panduan pengujian lengkap (bahasa Inggris) |
| [BACKLOG.md](BACKLOG.md) | Bug dan pekerjaan yang belum selesai (bahasa Inggris) |
| [deploy/DEPLOY.md](deploy/DEPLOY.md) | Pemasangan di server produksi (bahasa Inggris) |

> **Sebelum dipakai di server sungguhan**, baca laporan audit internal (AUDIT.md, sengaja tidak disimpan di git) dan ganti password admin awal.

---

## Teknologi

| Bagian | Teknologi |
|---|---|
| **Backend** | Python, FastAPI, SQLAlchemy, Alembic, Pydantic, APScheduler, aiosmtplib, FPDF2, openpyxl, Pillow, JWT |
| **Frontend** | React 18, Vite 5, Tailwind CSS, TanStack Query 5, React Router 6, React Hook Form, Zod, Recharts, jsPDF, SheetJS |
| **Database** | MySQL 8 |

Versi yang diuji: **Python 3.15** (paket di `requirements_315_win11.txt`), **MySQL 8.0.43**,
**Node.js 24**. Vite membutuhkan Node.js 18 atau 20 ke atas. Berkas `requirements.txt` berisi versi
paket lama dan **belum diuji** dengan kode saat ini.

---

## Fitur

| Modul | Keterangan |
|---|---|
| **Dasbor** | Ringkasan jumlah barang per status, peminjaman aktif, menunggu, dan terlambat, serta grafik per tahun |
| **Unit Inventaris** | Data unit dan barang fisik, foto, spesifikasi, impor Excel banyak sheet, ekspor CSV |
| **Nomor Seri** | Dipilih per unit: **Ya** (setiap barang wajib punya nomor seri yang unik) atau **Tidak** (mis. kabel, cukup jumlah) |
| **Daftar Barang** | Semua barang fisik dengan filter, ubah status Tersedia/Rusak, hapus, riwayat status, ekspor CSV |
| **Peminjaman** | Pilih barang yang tersedia (ada *Pilih semua*), unggah dokumen bertandatangan, setujui/tolak/batalkan, cetak PDF |
| **Perpanjangan** | Ajukan tanggal kembali baru beserta alasan, lalu disetujui atau ditolak |
| **Pengembalian** | Kondisi per barang (Baik/Rusak), alasan jika terlambat, verifikasi admin, cetak PDF |
| **Pelimpahan ke UPT** | Penerima dari daftar UPT, nama dan NIP penerima, unggah dokumen, cetak PDF |
| **Pemeliharaan** | Status *In Progress*, *Completed*, atau *Cancelled*; barang kembali sesuai hasilnya |
| **Data Master** | Petugas, peminjam (internal/eksternal), dan UPT (191 data awal) |
| **Akun Admin** | Hanya admin yang memiliki akun |
| **Log Aktivitas** | Riwayat tindakan dengan pencarian dan filter tanggal |
| **Pengingat Email** | Ke semua admin aktif yang punya email: H-2, hari jatuh tempo, dan setiap hari saat terlambat |
| **Ekspor** | PDF dan Excel pada daftar peminjaman, pengembalian, pelimpahan, pemeliharaan, dan UPT; CSV pada unit dan barang |
| **Arsip Transaksi** | Salinan data saat transaksi selesai, agar riwayat tetap sama walau data master berubah |

**Status barang:** Tersedia, Ditahan, Dipinjam, Pemeliharaan, Rusak, Dilimpahkan, Dihapuskan.

**Nomor transaksi:** `PJ-` (pinjam), `KB-` (kembali), `PL-` (pelimpahan), `PM-` (pemeliharaan),
diikuti tanggal dan nomor urut harian.

### Akses tanpa login

- **Terbuka untuk pengunjung (hanya baca):** dasbor, unit dan barang, peminjaman, pengembalian,
  pelimpahan, pemeliharaan, petugas, peminjam (termasuk NIP, telepon, email), UPT, dan dokumen PDF.
- **Khusus admin yang login:** menambah, mengubah, menghapus, menyetujui, memverifikasi, akun admin,
  log aktivitas, dan pengaturan email.
- **Tanpa login juga bisa:** mengunggah dokumen peminjaman (status Menunggu) dan dokumen pelimpahan
  (status Draft).
- **Sesi berakhir** saat pengguna keluar, password diganti, atau akun dinonaktifkan. Admin tidak
  bisa menonaktifkan atau menghapus akunnya sendiri.

---

## Struktur Folder

```
inventaris-alat-bmkg/
├── backend/
│   ├── app/
│   │   ├── api/v1/endpoints/   # Endpoint REST
│   │   ├── core/               # Konfigurasi, database, keamanan, log, email, jadwal, unggah, PDF
│   │   ├── models/             # Model SQLAlchemy
│   │   ├── repositories/       # Query database
│   │   ├── schemas/            # Validasi data masuk dan keluar
│   │   ├── services/           # Aturan bisnis
│   │   └── templates/emails/   # Template email
│   ├── alembic/                # Migrasi database
│   ├── assets/                 # Logo untuk PDF
│   ├── tests/                  # Pengujian otomatis backend
│   ├── uploads/                # Foto dan dokumen unggahan (tidak ikut git)
│   ├── logs/                   # Log server, rotasi harian (tidak ikut git)
│   ├── .env.example
│   ├── seed.py                 # Data awal
│   ├── make_thumbnails.py      # Gambar kecil untuk foto lama
│   ├── clear_data.py           # MENGHAPUS data (lihat peringatan di bawah)
│   ├── bmkg_upts.json          # Data awal UPT
│   ├── requirements_315_win11.txt
│   └── requirements.txt
├── frontend/
│   ├── src/                    # api, components, contexts, lib, pages, router
│   ├── e2e/                    # Pengujian tampilan di browser
│   └── .env.example
├── deploy/                     # Contoh konfigurasi server produksi dan cadangan
├── BACKLOG.md
├── TESTING.md
└── README.md
```

---

## Pemasangan

Contoh perintah memakai Windows PowerShell.

### 1. Database

Pastikan MySQL berjalan, lalu buat database:

```sql
CREATE DATABASE inventaris_bmkg CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci;
```

### 2. Backend

```powershell
cd backend
conda create -n invent315 python=3.15      # sekali saja
conda activate invent315
pip install -r requirements_315_win11.txt
Copy-Item .env.example .env
```

Isi `backend/.env`:

| Nama | Bawaan | Keterangan |
|---|---|---|
| `DATABASE_URL` | wajib | `mysql+mysqlconnector://user:password@localhost:3306/inventaris_bmkg`. Karakter khusus pada password di-URL-encode (`@` menjadi `%40`) |
| `SECRET_KEY` | wajib | Kunci token login. Buat acak: `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `ALGORITHM` | `HS256` | Algoritma token |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `60` | Masa berlaku token |
| `BASE_URL` | `http://localhost:8000` | Alamat backend untuk URL foto. Untuk panduan ini: `http://localhost:8001` |
| `PREFIX_DEPLOY_PATH` | kosong | Awalan path di server. **Kosongkan untuk komputer lokal** (contoh di `.env.example` perlu dihapus) |
| `UPLOAD_DIR` | `backend/uploads` | Lokasi file unggahan |
| `SQL_ECHO` | `false` | Tampilkan setiap query SQL |
| `DEBUG` | `true` | Saat ini tidak dipakai kode |
| `SMTP_ENABLED` | `true` | `false` mematikan email dan jadwal pengingat |
| `SMTP_HOST`, `SMTP_PORT` | `smtp.gmail.com`, `587` | Server email |
| `SMTP_USER`, `SMTP_PASSWORD` | kosong | Akun pengirim (untuk Gmail: *App Password*) |
| `SMTP_FROM_EMAIL`, `SMTP_FROM_NAME` | kosong, nama sistem | Pengirim yang tampil |
| `SMTP_TLS`, `SMTP_SSL` | `true`, `false` | Port 587: TLS. Port 465: SSL |
| `EMAIL_REMINDER_CRON_HOUR`, `..._MINUTE` | `8`, `0` | Jam pengingat harian (waktu server) |
| `REMINDER_CONCURRENCY` | `3` | Jumlah email pengingat yang dikirim bersamaan. Turunkan ke `1` jika server email menolak |
| `DB_POOL_SIZE`, `DB_MAX_OVERFLOW` | `10`, `20` | Koneksi database per proses. Jumlahnya dikali jumlah proses harus di bawah `max_connections` MySQL (bawaan 151) |
| `ACTIVITY_LOG_RETENTION_DAYS` | `0` | Hapus log aktivitas yang lebih tua dari sekian hari. `0` = simpan selamanya |
| `EMAIL_LOG_RETENTION_DAYS` | `0` | Sama, untuk log email |

Siapkan tabel dan data awal, lalu jalankan:

```powershell
alembic upgrade head
python seed.py
uvicorn app.main:app --reload --port 8001
```

- API: http://localhost:8001
- Pemeriksaan server dan database: http://localhost:8001/health
- Dokumentasi API interaktif (Swagger): http://localhost:8001/docs

Jika `SMTP_ENABLED=true`, jadwal pengingat ikut berjalan bersama server. Pembersihan harian (token
login yang sudah mati, dan log lama jika masa simpannya diisi) selalu berjalan, pertama kali 5 menit
setelah server hidup.

### 3. Frontend

Buka terminal kedua:

```powershell
cd frontend
Copy-Item .env.example .env
npm install
npm run dev
```

| Nama di `frontend/.env` | Keterangan |
|---|---|
| `VITE_PORT` | Port server pengembangan (bawaan `8080`) |
| `VITE_BACKEND_URL` | Tujuan penerusan `/api` dan `/uploads` (bawaan `http://localhost:8001`) |
| `VITE_API_BASE_URL` | Awalan alamat API (`/api/v1`) |
| `VITE_APP_BASE_PATH` | Alamat dasar aplikasi. **Untuk lokal isi `/`**. Contoh di `.env.example` adalah `/inventaris-app/`, sehingga aplikasi terbuka di `http://localhost:8080/inventaris-app/` |
| `VITE_MONITORING_STATION_URL` | Tautan menu *Monitoring Station* |

Buka http://localhost:8080.

### Akun awal

| Username | Password |
|---|---|
| `admin` | `admin123` |

**Segera ganti password ini dan isi email admin** (email diperlukan agar pengingat terkirim).
Email dapat diisi pada menu *Akun Admin*. Password admin **belum bisa diganti dari layar**
(FE-02 di [BACKLOG.md](BACKLOG.md)); sementara ini lewat Swagger:

1. Buka http://localhost:8001/docs, klik **Authorize**, masuk sebagai admin.
2. Jalankan `GET /api/v1/users` untuk melihat `id` akun.
3. Jalankan `PUT /api/v1/users/{user_id}` dengan isi `{"password": "password-baru-yang-panjang"}`.

---

## Memperbarui Aplikasi

1. Hentikan backend (`Ctrl+C`).
2. Cadangkan database:
   ```powershell
   mysqldump -u root -p --result-file=cadangan.sql inventaris_bmkg
   ```
   Simpan berkas cadangan di tempat aman. Isinya data pribadi dan tidak boleh ikut git.
3. Ambil kode terbaru, lalu pasang paket jika ada yang berubah (`pip install -r ...`, `npm install`).
4. Perbarui database:
   ```powershell
   cd backend
   alembic upgrade head
   alembic current        # harus menampilkan (head)
   ```
5. Jalankan kembali backend dan frontend.

Migrasi terbaru:

| Revisi | Perubahan |
|---|---|
| `bk1c2d3e4f5a` | Peminjaman yang pengembaliannya ditolak bisa mengajukan pengembalian baru |
| `sn1a2b3c4d5e` | Pilihan nomor seri per unit. Unit yang semua nomor serinya kosong atau `-` menjadi *Tidak*; tanda `-` dikosongkan |

---

## Aturan Singkat

- **Nomor seri "Ya":** wajib, unik di dalam unit, dan tidak boleh `-`.
- **Nomor seri "Tidak":** cukup jumlah, maksimal 10.000 barang sekali tambah. Peminjaman masih
  memilih barang satu per satu (atau *Pilih semua*).
- Pilihan *Ya* tidak bisa diubah menjadi *Tidak* selama masih ada barang bernomor seri.
- **Impor Excel:** unduh template dari aplikasi; setiap sheet satu unit, dengan baris
  `Pakai SN (Ya/Tidak)`.
- **Unggah:** foto (JPG, PNG, WEBP) maksimal 20 MB; dokumen bertandatangan (PDF, PNG, JPG)
  maksimal 10 MB.

---

## Pengujian

> **Pengujian otomatis MENGHAPUS SELURUH ISI database uji.** Gunakan database terpisah yang namanya
> berakhiran `_dummy` atau `_test`. Nama lain ditolak.

### Persiapan (sekali saja)

```sql
CREATE DATABASE invent_dummy CHARACTER SET utf8mb4;
```

```powershell
cd backend
Copy-Item tests\test.env.example tests\test.env
# buka tests\test.env lalu isi user dan password MySQL
```

### Backend

```powershell
conda activate invent315
cd backend
python -m pytest                      # semua, sekitar 6 menit
python -m pytest -k serial -v         # sebagian
```

Hasil yang diharapkan: `358 passed, 14 xfailed`. *xfailed* adalah bug yang sudah diketahui dan belum
diperbaiki.

### Frontend (browser otomatis)

Membutuhkan Microsoft Edge. Port 8011 dan 8091 harus kosong.

```powershell
conda activate invent315
cd frontend\e2e
npm install                           # sekali saja
python run.py                         # semua, sekitar 5 menit
python run.py SN-RULE                 # hanya yang namanya memuat SN-RULE
```

Perintah ini memeriksa import yang hilang, menguji penggabungan halaman, menyiapkan data, lalu
menguji tampilan. Hasil yang diharapkan: `36/36 lulus`.

### Frontend (pemeriksaan cepat tanpa server)

```powershell
cd frontend
npm run build                                  # kode bisa dibangun
node e2e\node_modules\eslint\bin\eslint.js --config e2e\eslint.config.js src
cd e2e
node --test fetchAll.test.mjs
node loopback_check.mjs                        # komputer mengantar respons besar?
```

Uji manual, pengujian API lewat Swagger, cara menambah pengujian, dan pemecahan masalah ada di
[TESTING.md](TESTING.md).

---

## Skrip Bantu

| Skrip | Fungsi |
|---|---|
| `python seed.py` | Menambah role, status barang, akun admin awal, dan UPT. Aman dijalankan ulang: data yang sudah ada dilewati |
| `python clear_data.py` | **Berbahaya.** Menghapus semua transaksi, inventaris, peminjam, petugas, UPT, log, akun selain `admin`, dan isi folder unggahan (`UPLOAD_DIR`) pada database di `backend/.env`. Meminta nama database diketik sebagai konfirmasi |
| `python make_thumbnails.py` | Membuat gambar kecil untuk foto yang diunggah sebelumnya. Aman dijalankan ulang; foto asli tidak diubah |

---

## Catatan untuk Server Produksi

Panduan di atas untuk komputer pengembang. Untuk server, ikuti [deploy/DEPLOY.md](deploy/DEPLOY.md)
(HTTPS, web server, akun database terbatas, cadangan). Konfigurasi nginx dan layanan Linux di folder
itu **belum diuji**. Minimal:

- Selesaikan temuan keamanan yang masih terbuka di laporan audit internal (AUDIT.md, sengaja tidak disimpan di git).
- Jalankan `uvicorn` **tanpa** `--reload`.
- Bangun frontend (`npm run build`) dan sajikan folder `frontend/dist` lewat web server. Jangan
  memakai server pengembangan Vite.
- Gunakan HTTPS, `SECRET_KEY` acak yang panjang, password admin baru, dan akun database khusus
  (bukan `root`).
- Cadangkan database dan folder `uploads` secara rutin.

---

## Pemecahan Masalah

| Gejala | Penyebab dan solusi |
|---|---|
| `Unknown column 'has_serial_number'` | Database belum diperbarui: `alembic upgrade head` |
| `Field required: DATABASE_URL / SECRET_KEY` | `backend/.env` belum dibuat atau perintah tidak dijalankan dari folder `backend` |
| Foto tidak tampil di komputer lokal | Kosongkan `PREFIX_DEPLOY_PATH` dan isi `BASE_URL=http://localhost:8001` |
| Halaman terbuka kosong di `localhost:8080` | Periksa `VITE_APP_BASE_PATH` (lokal: `/`) |
| Foto lama pada daftar unit lambat dimuat | Jalankan sekali: `python make_thumbnails.py` |
| Email tidak terkirim | `SMTP_ENABLED=true`, user dan *App Password* benar, admin punya email; lihat `backend/logs` |
| Halaman atau ekspor kadang menggantung di komputer pengembang | Jalankan `node frontend/e2e/loopback_check.mjs` (OPS-12 di [BACKLOG.md](BACKLOG.md)) |

---

## Konvensi

- Nama kode, variabel, dan fungsi dalam bahasa Inggris.
- Komentar logika, label antarmuka, dan pesan notifikasi dalam bahasa Indonesia.
