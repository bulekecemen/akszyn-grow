# CLI Panel SMM — pusatpanelsmm.com

Tool command-line berbahasa Indonesia untuk cek saldo, melihat layanan, membuat order
(kuota & komentar Facebook), dan memantau status order lewat API JSON pusatpanelsmm.com.

## Endpoint

Spesifikasi menyebut `https://pusatpanelsmm.com/api/json.php`, namun alamat itu mengembalikan
**404 File not found**. Endpoint yang aktif (dicek 2026-11) adalah
`https://pusatpanelsmm.com/api/json.php` — dipakai sebagai default dan bisa diganti lewat variabel
lingkungan `SMM_API_URL`. Contoh cURL di bawah sudah memakai alamat yang aktif.

## Instalasi

```bash
cd smm_panel
pip install requests          # Python 3.8+
cp config.example.json config.json   # lalu isi kredensial
python3 smm_panel.py --dry-run       # coba dulu tanpa mengirim order sungguhan
python3 smm_panel.py                 # mode normal
```

## Isi `config.json`

```json
{
  "api_key": "API_KEY_KAMU",
  "secret_key": "SECRET_KEY_KAMU"
}
```

- Kunci tidak ditulis di dalam kode. Alternatif: set variabel lingkungan `SMM_API_KEY` dan
  `SMM_SECRET_KEY` (diutamakan di atas `config.json`).
- Di layar kunci hanya ditampilkan 8 karakter pertama + `...`.
- `config.json` dan `orders.json` sudah dimasukkan ke `.gitignore` — jangan di-commit.

## Menu

| No | Menu | Action API |
|---|---|---|
| 1 | Cek profil & saldo — nama, username, email, `Saldo saat ini` | `profile` |
| 2 | Lihat / cari layanan — tabel ID, Kategori, Nama, Min, Max, Harga, Logo/Tipe, Kecepatan; cari kata kunci (cocok ke `category` & `name`, bisa beberapa kata mis. `facebook comment`); ketik ID untuk detail + `note` lengkap | `services` |
| 3 | Order layanan kuota — validasi `min`/`max`, estimasi biaya `(quantity/1000) × price`, cek saldo, ringkasan, konfirmasi Y/N | `order` + `quantity` |
| 4 | Order komentar Facebook — komentar diketik manual (akhiri baris kosong) atau dari file `.txt` (baris kosong dilewati); tampil jumlah & 5 contoh, konfirmasi Y/N; dikirim sebagai satu field `komen` dipisah baris baru | `order` + `komen` |
| 5 | Cek status order sekali | `status` |
| 6 | Pantau status otomatis — interval (default 30 dtk) & batas waktu (default 60 mnt); berhenti saat `Success` / `Partial` / `Canceled` atau Ctrl+C | `status` berulang |
| 7 | Riwayat order lokal dari `orders.json` (order_id, service, target, quantity/jumlah komentar, status, waktu order) | – |
| 8 | Aktif/nonaktifkan mode dry-run | – |
| 0 | Keluar | – |

**Mode dry-run** (`--dry-run` atau menu 8): request order hanya dicetak (kunci disamarkan),
endpoint order tidak dipanggil. Cek profil/layanan/status tetap memanggil API karena tidak
menimbulkan biaya.

## Penanganan error

- Keberhasilan dibaca dari `"status"` di JSON (HTTP selalu 200). Bila `status: false`,
  `data.msg` ditampilkan apa adanya dan order tidak dianggap berhasil.
- `Saldo Tidak Mencukupi` → pesan jelas + saran isi ulang saldo; menu 3 juga memperingatkan
  sebelum submit bila estimasi biaya melebihi saldo.
- Timeout/koneksi gagal, respon bukan JSON, layanan tidak ditemukan, quantity di luar
  min/max, quantity bukan angka, dan field wajib kosong ditangani dengan pesan Indonesia.

## Catatan harga

Estimasi memakai asumsi umum panel SMM: `price` = harga per **1.000 unit**. Verifikasi ke
dokumentasi / halaman layanan pusatpanelsmm.com sebelum order berbayar. Pastikan
penggunaan layanan sesuai ketentuan platform terkait.

## Alur singkat

1. **Cek saldo** (menu 1) — pastikan saldo cukup.
2. **Lihat layanan** (menu 2) — cari mis. `tiktok followers`, catat ID, cek min/max/harga/note.
3. **Order** (menu 3 untuk kuota, menu 4 untuk komentar) — cek ringkasan & estimasi, ketik `Y`.
   Coba dulu dengan `--dry-run`.
4. **Pantau status** (menu 6) — tunggu sampai `Success`/`Partial`/`Canceled`; riwayat di menu 7.

## Contoh cURL

Cek profil:
```bash
curl -X POST "https://pusatpanelsmm.com/api/json.php" \
  -F "api_key=****************" \
  -F "secret_key=****************" \
  -F "action=profile"
```

Daftar layanan:
```bash
curl -X POST "https://pusatpanelsmm.com/api/json.php" \
  -F "api_key=****************" \
  -F "secret_key=****************" \
  -F "action=services"
```

Order layanan kuota:
```bash
curl -X POST "https://pusatpanelsmm.com/api/json.php" \
  -F "api_key=****************" \
  -F "secret_key=****************" \
  -F "action=order" \
  -F "service=52532" \
  -F "data=https://www.facebook.com/photo/?fbid=..." \
  -F "quantity=1000"
```

Order komentar Facebook (field `komen` multi-baris):
```bash
curl -X POST "https://pusatpanelsmm.com/api/json.php" \
  -F "api_key=****************" \
  -F "secret_key=****************" \
  -F "action=order" \
  -F "service=52090" \
  -F "data=https://www.facebook.com/photo/?fbid=..." \
  -F "komen=Mantap sekali, semoga bermanfaat 🙏
Terima kasih infonya, sangat membantu 🙏
Keren, lanjutkan terus 🔥"
```

Cek status order:
```bash
curl -X POST "https://pusatpanelsmm.com/api/json.php" \
  -F "api_key=****************" \
  -F "secret_key=****************" \
  -F "action=status" \
  -F "id=3126402"
```

## Tes tanpa API sungguhan

```bash
python3 tests/test_mock_api.py   # semua respons API dipalsukan, tidak ada request keluar
```
