# Akszyn Store

Website penjualan layanan digital (followers, likes, views, akun siap pakai) dengan
frontend HTML + CSS + JavaScript vanilla dan backend Python murni (modul standar
`http.server` + `sqlite3`). Tanpa framework, tanpa build tool, tanpa `pip install`.

```
akszyn/
├── index.html            katalog publik
├── admin.html            panel pemilik
├── app.py                backend + server statis
├── README.md
├── assets/
│   ├── logo-mark.svg     mark logo (transparan)
│   ├── logo-mark.png     mark logo PNG 512px
│   ├── favicon.svg       mark di atas tile gelap (varian latar gelap)
│   ├── favicon.png       favicon PNG 256px
│   └── apple-touch-icon.png
├── tools/make_logo_png.py  (opsional) render ulang PNG logo, butuh Pillow
└── data/toko.db          dibuat otomatis saat pertama kali jalan
```

## Cara menjalankan

```bash
python3 app.py            # port 8000
python3 app.py 9000       # atau port lain (bisa juga PORT=9000 python3 app.py)
```

- Katalog: http://localhost:8000/
- Admin:   http://localhost:8000/admin

Database `data/toko.db` beserta 6 produk contoh, pengaturan pembayaran, dan akun admin
dibuat otomatis. Hapus file tersebut untuk reset ke data awal.

`index.html` juga bisa dibuka langsung tanpa server (file://). Pada mode ini produk
contoh ditampilkan dan pesanan disimpan ke `localStorage` (`akszyn_orders`).

## Akun admin bawaan

| Username | Password  |
|----------|-----------|
| admin    | admin123  |

> **PERINGATAN:** dashboard menampilkan peringatan kuning selama password bawaan masih dipakai. Segera ganti password sebelum produksi lewat
> **Admin → Pengaturan → Ganti password admin**. Password disimpan sebagai hash
> PBKDF2-HMAC-SHA256 (200.000 iterasi, salt acak). Sesi memakai token acak di cookie
> `HttpOnly; SameSite=Lax` (otomatis `Secure` di balik HTTPS), berlaku 12 jam.
> Login dibatasi 8 percobaan gagal / 5 menit per IP.

## Daftar endpoint (JSON)

| Metode | Path | Keterangan |
|---|---|---|
| GET  | `/api/products` | daftar produk aktif |
| GET  | `/api/settings` | nomor WA CS + metode pembayaran |
| GET  | `/api/stats` | statistik hero (layanan, pelanggan, pesanan selesai) |
| POST | `/api/order` | buat pesanan, status awal `menunggu_pembayaran`; body invalid → 400 |
| POST | `/api/login` | `{username, password}` → set cookie sesi |
| POST | `/api/logout` | hapus sesi |
| GET  | `/api/me` | info admin yang login (401 bila belum) |
| GET  | `/api/admin/stats` | total pesanan, pendapatan, produk aktif, pesanan menunggu |
| GET  | `/api/admin/orders` | daftar pesanan (500 terbaru) |
| POST | `/api/admin/orders/status` | `{id, status}` — status: `menunggu_pembayaran`, `dibayar`, `diproses`, `selesai`, `batal` |
| GET  | `/api/admin/products` | semua produk (termasuk nonaktif) |
| POST | `/api/admin/products` | tambah (tanpa `id`) atau ubah (dengan `id`) produk |
| POST | `/api/admin/products/<id>/delete` | nonaktifkan produk |
| GET/POST | `/api/admin/settings` | nomor WA & metode pembayaran |
| POST | `/api/admin/password` | `{old_password, new_password}` |
| GET  | `/api/admin/export?type=orders&month=YYYY-MM` | unduh CSV pesanan satu bulan (WIB) + total & pendapatan |
| GET  | `/api/content` | testimoni & FAQ untuk katalog |
| GET  | `/api/qris-image` | gambar QRIS resmi yang diunggah pemilik |
| POST | `/api/admin/content` | `{testimonials:[{name,role,rating,text}], faqs:[{q,a}]}` |
| POST | `/api/admin/qris` | `{image:"data:image/png;base64,..."}` (PNG/JPG/WEBP, maks 2 MB) |
| POST | `/api/admin/qris/delete` | hapus gambar QRIS |
| POST | `/api/admin/testi-image` | `{image:"data:image/...;base64,..."}` → `{url}` gambar testimoni (maks 2 MB) |
| GET  | `/api/testi-image/<nama>` | file gambar testimoni / galeri / ulasan |
| POST | `/api/order/proof` | `{code, whatsapp, image}` unggah bukti transfer (wajib, PNG/JPG/WEBP maks 2 MB, hanya saat `menunggu_pembayaran`) |
| GET  | `/api/admin/proof/<id>` | gambar bukti transfer pesanan (khusus admin) |
| GET  | `/api/promos/active` | kode promo aktif yang ditandai tampil di banner katalog |
| POST | `/api/review` | `{code, whatsapp, name, rating, text, image?}` ulasan pembeli (pesanan harus `selesai`, 1 ulasan per pesanan, status awal `pending`) |
| GET  | `/api/admin/reviews` | daftar ulasan pembeli |
| POST | `/api/admin/reviews/status` | `{id, status}` — `approved` / `rejected` / `pending` |
| POST | `/api/admin/reviews/delete` | `{id}` |
| GET  | `/api/admin/content` | testimoni, FAQ, galeri (untuk editor admin) |
| POST | `/api/admin/gallery` | `{items:[{image, caption}]}` galeri bukti pesanan (maks 30) |
| GET  | `/api/admin/revenue?months=12` | data grafik pendapatan per bulan |
| POST | `/api/promo/check` | `{code, product_id, qty}` → subtotal, diskon, total (dibatasi 20 cek/menit per IP) |
| GET/POST | `/api/admin/promos` | daftar / buat-ubah kode promo (`type`: `percent`/`fixed`) |
| POST | `/api/admin/promos/delete` | `{id}` hapus kode promo |
| GET  | `/api/admin/notify?after=<id>` | pesanan baru setelah id tertentu (notifikasi dashboard) |
| GET  | `/api/admin/top-products?days=30` | produk terlaris (0 = semua waktu) |
| GET  | `/api/admin/export?type=monthly` | unduh CSV ringkasan pesanan & pendapatan per bulan |

Semua endpoint `/api/admin/*` tanpa cookie sesi valid → **HTTP 401**.
Semua query SQLite memakai parameter terikat (`?`).

`POST /api/order` menerima `promo_code` opsional; diskon dihitung ulang di server dan
pemakaian kode bertambah (dikembalikan bila pesanan dibatalkan). Kode contoh: `HEMAT10`
(10%, min. Rp20.000, maks. potongan Rp25.000) — hapus/ubah di **Admin → Kode Promo**.

Notifikasi pesanan baru: dashboard memeriksa tiap 15 detik, menampilkan pop-up, angka di
ikon lonceng, judul tab, bunyi (Web Audio, tanpa file), dan opsional notifikasi browser.

Contoh body `POST /api/order`:

```json
{"product_id":1,"qty":1000,"buyer_name":"Budi","whatsapp":"081234567890",
 "target":"@budi.store","note":"","payment_method":"dana"}
```

Total = `harga × qty / price_per` (misal Rp15.000 per 1.000 followers). Stok berkurang
saat pesanan dibuat dan dikembalikan bila status diubah ke `batal`.

## Integrasi pusatpanelsmm.com (order otomatis)

Atur di **Admin → Pengaturan → Integrasi pusatpanelsmm.com**: API key, secret key (disimpan di
`data/toko.db`, tampil disamarkan; variabel lingkungan `SMM_API_KEY` / `SMM_SECRET_KEY` diutamakan
bila diset), markup keuntungan (%), interval cek status, dan dua sakelar otomatis.

- **Ambil dari Panel** (Admin → Produk): cari layanan panel, harga jual otomatis =
  modal/1.000 × (1 + markup) dibulatkan ke atas per Rp100 (bisa diedit sebelum **Impor**).
  Layanan komentar diimpor sebagai produk tipe `komen` — pembeli mengisi daftar komentar
  (satu per baris) dan jumlah = banyaknya komentar. **Perbarui harga tertaut** menarik harga
  modal terbaru untuk semua produk tertaut.
- **Teruskan otomatis**: saat pesanan ditandai **Dibayar**, pesanan produk tertaut dikirim ke
  panel (`action=order` + `quantity` atau `komen`, multipart/form-data) oleh thread latar; status
  toko menjadi **Diproses**. Gagal (mis. `Saldo Tidak Mencukupi`) tampil di tabel pesanan dengan
  tombol **Kirim ulang ke panel**. Penguncian atomik mencegah order terkirim dobel.
- **Status otomatis**: tiap interval (min. 30 dtk) thread latar memanggil `action=status`
  untuk pesanan Dibayar/Diproses: `Success` → **Selesai**, `Canceled` → **Batal** (stok & kuota
  promo dikembalikan), `Partial` dibiarkan Diproses agar dicek manual. Tombol **Cek panel**
  tersedia per pesanan.
- Endpoint admin: `GET/POST /api/admin/smm/config`, `POST /api/admin/smm/test`,
  `/services` `{keyword}`, `/import`, `/reprice`, `/forward` `{id}`, `/check` `{id}`.
- Endpoint yang dipakai: `https://pusatpanelsmm.com/api/json.php` (alamat `api.json.php` mengembalikan 404). Bisa diganti lewat variabel `SMM_API_URL`.
- Harga panel diasumsikan per 1.000 unit — verifikasi ke panel sebelum dipakai.
- Tes tanpa panel sungguhan: salin `app.py` + `tools/test_smm_mock.py` ke folder kosong lalu
  `python3 test_smm_mock.py` (memakai server tiruan & database terpisah).

## Pembayaran

Mode bawaan: **pembayaran manual dengan bukti transfer wajib**. Pembeli mengunggah foto/screenshot bukti transfer di halaman pembayaran (atau nanti lewat menu **Kirim Bukti**); tombol konfirmasi WhatsApp baru aktif setelah bukti terkirim. Bukti disimpan privat di `data/uploads/bukti/` dan hanya bisa dilihat admin. Pesanan yang sudah punya bukti tidak ikut dibatalkan otomatis setelah 24 jam. Setelah pesanan dibuat, pembeli melihat nomor
transaksi, total, nomor tujuan (QRIS / DANA / OVO / GoPay / Bank), instruksi, dan tombol
konfirmasi WhatsApp berisi pesan otomatis. Pemilik memeriksa mutasi lalu mengubah status
ke `dibayar` → `diproses` → `selesai` di panel admin. Nomor rekening/e-wallet adalah data
contoh dan dapat diubah di **Admin → Pengaturan**. Unggah gambar QRIS resmi lewat **Admin → Pengaturan →
Gambar QRIS resmi** (disimpan di `data/uploads/`); selama belum diunggah, pembeli melihat
gambar QR contoh.

### Integrasi payment gateway untuk produksi

Pola umum (berlaku untuk ketiganya):
1. Di `h_order` (app.py), setelah pesanan disimpan, panggil API gateway dengan
   `urllib.request` (modul standar) memakai server key dari environment variable
   (`os.environ["MIDTRANS_SERVER_KEY"]`, dsb.) — **jangan** simpan key di HTML.
2. Kembalikan URL/token pembayaran ke frontend dan arahkan pembeli ke sana
   (ganti isi `showPayment()` di `index.html`).
3. Tambahkan endpoint webhook, misal `POST /api/payment/webhook`, verifikasi tanda
   tangan, lalu ubah status pesanan menjadi `dibayar` secara otomatis.

- **Midtrans (Snap)** — `POST https://app.sandbox.midtrans.com/snap/v1/transactions`
  dengan Basic Auth `server_key:`; body `transaction_details.order_id` = kode pesanan,
  `gross_amount` = total. Respons `redirect_url`. Notifikasi: verifikasi
  `signature_key = SHA512(order_id + status_code + gross_amount + server_key)`.
  Dokumentasi: https://docs.midtrans.com
- **Xendit (Invoice / QRIS)** — `POST https://api.xendit.co/v2/invoices` dengan Basic
  Auth `secret_key:`; body `external_id`, `amount`, `payer_email` (opsional). Respons
  `invoice_url`. Webhook: cocokkan header `x-callback-token` dengan token dashboard.
  Dokumentasi: https://docs.xendit.co
- **Stripe (Checkout)** — `POST https://api.stripe.com/v1/checkout/sessions`
  (form-encoded, Bearer `sk_...`), `mode=payment`, `line_items`, `success_url`,
  `cancel_url`, `metadata[order_code]`. Respons `url`. Webhook: verifikasi header
  `Stripe-Signature` (HMAC-SHA256 dari `timestamp.payload` dengan signing secret).
  Catatan: Stripe memakai IDR dalam satuan terkecil dan dukungan metode lokal terbatas.
  Dokumentasi: https://stripe.com/docs/payments/checkout

Gunakan HTTPS (reverse proxy Nginx/Caddy) di produksi agar cookie sesi bertanda `Secure`.

## Checklist kustomisasi

- [ ] Ganti password `admin123` (Admin → Pengaturan).
- [ ] Ganti nomor WA CS `6281234567890` (Admin → Pengaturan) — dipakai tombol CS mengambang dan konfirmasi pesanan.
- [ ] Ganti nomor rekening / e-wallet dan unggah gambar QRIS resmi (Admin → Pengaturan).
- [ ] Sesuaikan harga, stok, minimal pesan, dan produk (Admin → Produk → Simpan / Edit / Tambah Produk).
- [ ] Ganti testimoni & FAQ contoh lewat **Admin → Testimoni & FAQ**; email dan jam operasional di `index.html`.
- [ ] Sesuaikan angka dasar statistik hero di `h_public_stats` (app.py).
- [ ] Bila mengubah logo: edit `<symbol id="akz-mark">` di `index.html` & `admin.html`,
      `assets/*.svg`, lalu render ulang PNG (`python3 tools/make_logo_png.py`, butuh Pillow).
- [ ] Integrasikan payment gateway (lihat di atas) dan jalankan di balik HTTPS.
- [ ] Backup rutin folder `data/` (toko.db + uploads) (unduh juga laporan CSV bulanan dari Admin → Pesanan → Ekspor laporan).

Catatan laporan: file CSV memakai pemisah `;` dan UTF-8 BOM agar langsung rapi di Excel berbahasa Indonesia. Pendapatan = pesanan berstatus dibayar/diproses/selesai.
