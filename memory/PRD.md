# Akszyn Store — PRD

## Original problem statement
Website penjualan layanan digital "Akszyn Store" (followers, likes, views, akun siap pakai). HTML+CSS+JS vanilla frontend (index.html, admin.html), Python stdlib backend (app.py: http.server + sqlite3, data/toko.db), README. Logo SVG mark "A" + pulse line gradient #7C5CFC→#22D3EE, wordmark Sora; favicon PNG/SVG. Katalog (glass pill navbar, hero, 6 kartu, modal pesanan + localStorage fallback, 3 langkah, testimoni, FAQ, WA float, footer). Admin (login PBKDF2 + cookie HttpOnly SameSite=Lax, stats, orders status, products CRUD, 401 protection). Payment manual QRIS/DANA/OVO/Bank + README Midtrans/Xendit/Stripe. Extras: click/scroll/nav/CS animations, add product, change admin password, tidy product list.

## User choices
- Payment: manual instructions + WhatsApp confirmation
- Payment accounts: sample data, editable in admin

## Architecture
- /app/akszyn/{index.html, admin.html, app.py, README.md, assets/, tools/make_logo_png.py, data/toko.db}
- Preview: frontend supervisor runs `python3 ../akszyn/app.py` (PORT=3000) for pages; /api → backend/server.py (ASGI adapter calling app.handle) on 8001; shared SQLite.
- Standalone: `python3 app.py` → port 8000.

## Implemented (2026-06)
- All API endpoints + /api/settings, /api/stats, /api/admin/products (GET), /api/admin/settings, /api/admin/password
- Login rate-limit, order rate-limit (10/10min/IP), auto-cancel unpaid orders after 24h (stock restored)
- Catalog with category filters, order modal, payment instructions view, sample QRIS, WA links
- Admin: stats, order search/filter/status, product inline edit/edit modal/add/deactivate/activate, payment methods & WA settings, change password
- Export laporan CSV (pesanan per bulan WIB + ringkasan pendapatan per bulan), anti formula-injection
- Upload QRIS resmi (disk data/uploads, tampil di modal pembayaran), Testimoni & FAQ dikelola dari admin, grafik pendapatan per bulan (6/12 bulan) di dashboard
- Notifikasi pesanan baru (polling 15 dtk, pop-up, lonceng, bunyi Web Audio, notifikasi browser), kode promo (persen/nominal, min belanja, maks potongan, kuota, kedaluwarsa), produk terlaris (30/90/semua)
- Ulasan pembeli terverifikasi (kode transaksi + WA, pesanan selesai, moderasi admin), galeri bukti (slider), banner promo katalog (flag 'Tampil di banner'), gambar testimoni
- Bukti transfer wajib (upload di halaman bayar / menu Kirim Bukti, privat untuk admin, tombol WA terkunci sampai bukti terkirim, notifikasi bukti masuk, tombol Tandai Dibayar)
- Code review fixes: path traversal /assets diblok (allow-list), peringatan password bawaan di dashboard, auto-expire juga dipicu katalog, pruning rate-limit
- Tested: backend 100%, frontend all flows pass (iteration_1)

## Backlog
- P1: real payment gateway (Midtrans/Xendit)
- P2: order tracking page for buyers

## SMM Panel CLI (2026-11)
- /app/smm_panel/: smm_panel.py (requests, multipart/form-data, menu 0-8, dry-run, orders.json), config.example.json, config.json (placeholder), comments.txt, README.md, tests/test_mock_api.py (mocked API)
- Not tested against real API (credentials not provided)
- Integrasi pusatpanelsmm.com di toko (2026-11): impor layanan + markup, perbarui harga tertaut, teruskan otomatis saat Dibayar (thread latar, klaim atomik), status otomatis Success→Selesai/Canceled→Batal, produk tipe komen. Endpoint aktif api/json.php (api.json.php 404). Belum diuji dengan kunci asli.
- 2026-11-28: Peringatan saldo panel (banner dashboard: low/critical, cek ulang, batas di Pengaturan; worker cek saldo tiap 10 mnt & setelah order), halaman /lacak (lacak.html, POST /api/order/track kode+WA, timeline + progres dari panel, auto-refresh 60s), laba bersih per bulan (orders.cost snapshot, /api/admin/revenue cost/profit/uncosted, garis laba di grafik, CSV bulanan modal & laba). Teruji iteration_7 (backend 16/16).
  Catatan: DB berisi kunci API panel ASLI pemilik (saldo Rp 0) — jangan uji order nyata.
- 2026-11-28: Katalog penuh panel (3.998 layanan, sinkron otomatis tiap 6 jam, products.category/smm_auto, /api/catalog + /api/catalog/items paging/filter/search, chip platform + kategori + cari di toko, admin cari produk). Pembayaran otomatis Midtrans Snap (/api/pay/create, /api/pay/status, webhook /api/payment/midtrans dgn signature + Status API, worker rekonsiliasi 60 dtk; lunas -> Dibayar -> auto-forward panel, tanpa bukti). Gateway hanya aktif jika MIDTRANS_SERVER_KEY (Mid-server-/SB-Mid-server-) & MIDTRANS_CLIENT_KEY valid — saat ini kunci tersimpan TIDAK valid (berisi kunci panel), toko fallback manual. Teruji iteration_8 (20/20).
- 2026-11-28: Deteksi platform diperbaiki (nama layanan > kategori > logo; kategori traffic tanpa platform -> 'website'; platform baru kick/soundcloud/pinterest/reddit). Filter chip kini hanya menampilkan platform terpilih.
- 2026-11-28: Katalog dirapikan: sidebar platform vertikal + logo brand (simple-icons inline), layanan jadi baris vertikal dikelompokkan per kategori (label dibersihkan), mobile toggle. Sinkron: tipe_menu 2 = komentar custom, tipe 3-5 disembunyikan, satuan dari nama. Teruji iteration_9.
