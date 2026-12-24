# Sambung Kata Helper — Discord Bot

**Bahasa:** **Indonesia (Default)** | [English](#english)

Bot Discord untuk membantu permainan **Sambung Kata** dengan pencarian super cepat berbasis **Rust** (`sambung_kata_rs.dll`, otomatis fallback ke Python jika DLL tidak tersedia).

---

## Bahasa Indonesia

### Fitur Utama
- **Pencarian Multi-Huruf & Cepat**: Mendukung 1 huruf atau lebih (misalnya `k`, `ks`, `ng`, `str`) dengan engine Rust yang mem-pre-index seluruh kamus (`150.000+` kata).
- **3 Mode Pencarian**:
  - **Awalan** (`prefix`) — kata yang dimulai dengan huruf/kombinasi tertentu
  - **Akhiran** (`suffix`) — kata yang diakhiri huruf/kombinasi tertentu
  - **Mengandung** (`contains`) — kata yang mengandung kombinasi huruf di mana saja
- **Shortcut Inline**: Ketik langsung `awalan:ks`, `akhiran:ng`, atau `cari:ks` di channel.
- **4 Urutan Hasil**: `A–Z`, `Terpendek`, `Terpanjang`, dan `Tersulit` (memprioritaskan huruf akhir sulit seperti `X, Q, Z, V, F, W, Y, K, J`).
- **Output Rapi + Paginasi**: Daftar kata ditampilkan dari atas ke bawah (`24` kata per halaman) dengan tombol `◀️ Sebelumnya` dan `Berikutnya ▶️`.
- **Pengaturan Per User**: Setiap user punya pengaturan sendiri lewat `/pengaturan`, `!pengaturan`, atau tombol **Mulai pencarian**.
- **Channel Pribadi**: User bisa membuat dan menghapus channel privat sendiri (`/buat-channel`, `/hapus-channel`, `!buatchannel`, `!hapuschannel`, atau tombol **Buat channel sendiri**).
- **Tambah Kata**: User bisa menambahkan 1 kata baru (khusus huruf `a–z`, tanpa spasi/angka/simbol, otomatis cek duplikat) lewat `/tambah-kata` atau `!tambah`.
- **Konverter Foto**: Attach/reply gambar lalu `!convert <format>`. Masuk: JPG, JPEG, PNG, WEBP, GIF, AVIF, HEIC, HEIF, BMP, TIFF, SVG, ICO, APNG, JFIF. Keluar: JPG, PNG, WEBP, GIF, AVIF, BMP, TIFF, ICO. Tanpa slash command, hanya prefix teks.
- **Dashboard Web untuk Owner**: Panel admin di browser yang ikut berjalan bersama bot — kelola kamus, setting, dan channel pribadi secara live tanpa restart (lihat [Dashboard Web](#dashboard-web-panel-owner)).
- **System Tray Launcher**: Jalankan lewat `sh.bat` untuk memilih mode **Terminal** atau **System Tray** (`tray.py`), atau langsung membuka dashboard dari menu tray.

### Daftar Command
| Command | Fungsi |
| :--- | :--- |
| `/pengaturan` / `!pengaturan` | Buka panel pengaturan pencarian pribadi |
| `/buat-channel` / `!buatchannel` | Buat channel pribadi untuk memakai bot |
| `/hapus-channel` / `!hapuschannel` | Hapus channel pribadi milik sendiri |
| `/tambah-kata` / `!tambah <kata>` | Tambah 1 kata baru ke kamus (`a–z`) |
| `!cek <kata>` | Cek apakah kata ada di kamus lokal & API |
| `!convert <format>` + gambar | Konversi foto ke `jpg/png/webp/gif/avif/bmp/tiff/ico` (alias `!konvert`, `!convertfoto`, `!ubahformat`, `!toimg`) |
| `!reload` | Muat ulang `data/kamus.json` (izin *Manage Messages*) |
| `!sync` | Sinkronkan slash command ke server (izin *Manage Server*) |

### Persiapan & Instalasi
Disarankan **Python 3.11+**.

1. **Install dependensi Python:**
   ```powershell
   pip install -r requirements.txt
   ```
2. **Konfigurasi Discord Bot:**
   - Buat aplikasi & bot di [Discord Developer Portal](https://discord.com/developers/applications).
   - Aktifkan **Message Content Intent** di menu **Bot**.
   - Undang bot dengan scope `bot` + `applications.commands` dan izin:
     - `View Channels`, `Send Messages`, `Embed Links`, `Read Message History`
     - `Manage Channels` *(opsional, diperlukan untuk fitur `/buat-channel` & `/hapus-channel`)*
3. **Buat file `.env`:**
   Salin `.env.example` menjadi `.env`, lalu isi:
   ```env
   DISCORD_TOKEN=token_bot_kamu
   CHANNEL_ID=id_channel_utama
   ```
   > **Catatan:** Jangan pernah membagikan atau mengunggah file `.env` ke GitHub.

### (Opsional) Build Ulang Rust Core
File `sambung_kata_rs.dll` sudah tersedia untuk Windows 64-bit. Jika ingin compile ulang (membutuhkan [Rust](https://rustup.rs/)):
```powershell
cd rust_core
cargo build --release
copy target\release\sambung_kata_rs.dll ..\sambung_kata_rs.dll
```
Rebuild diperlukan agar dashboard mendapat dukungan penuh dari Rust core: ekspor FFI baru `sk_remove_word` (hapus kata), `sk_set_weights` (bobot urutan "Tersulit" yang langsung aktif), dan `sk_extra_count`, serta query kosong di `sk_search_page` untuk menjelajah seluruh kamus. DLL lama tetap aman dipakai: simbol yang tidak ada terdeteksi saat load, dan fitur dashboard terkait melaporkan diri tidak tersedia tanpa membuat bot crash.

### Menjalankan Bot
- **Lewat launcher (`sh.bat`):**
  ```powershell
  .\sh.bat
  ```
  Pilih `[1]` untuk terminal langsung, `[2]` untuk berjalan di system tray Windows, atau `[3]` untuk menghentikan bot.
- **Langsung lewat Python:**
  ```powershell
  python bot.py
  ```

### Dashboard Web (Panel Owner)
Server web kecil (aiohttp) yang **menempel di proses bot**: otomatis aktif saat bot dimulai, dan setiap perubahan setting atau kata langsung berlaku **tanpa restart bot**. Tidak ada dependensi Python baru — `aiohttp` sudah dipakai bot.

**Akses & keamanan**
- Default hanya mendengarkan di `http://127.0.0.1:8787` (localhost saja). Jika port sedang terpakai, dicoba hingga 12 port berurutan.
- Login memakai token. Urutan sumber token: environment variable `DASHBOARD_TOKEN` → file `data/.dashboard_token` yang sudah ada → token acak baru (`secrets.token_urlsafe(18)`) yang disimpan ke `data/.dashboard_token`.
- URL dan token dicetak di terminal setiap kali bot dimulai. Jangan bagikan token, dan jangan meng-commit `data/.dashboard_token`.
- Semua setting disimpan ke `data/settings.json`. Host/port dashboard bisa diubah dari halaman **Penalaan** (port `1024–65535`) dan berlaku setelah bot dimulai ulang.
- Jalan pintas: pilih `[4] Buka dashboard di browser` di `sh.bat`, atau **Buka Dashboard** pada menu tray. Alamatnya dibaca dari `data/.dashboard_url` yang ditulis bot saat start, jadi tetap benar walau portnya bergeser.

**Tema terang / gelap**
Pertama kali dibuka, dashboard mengikuti pengaturan gelap-terang OS. Tombol **☾ Gelap** / **☀ Terang** di kanan atas (juga muncul di halaman login) untuk memilih manual, dan pilihan itu tersimpan di browser ini lewat `localStorage` — tidak ikut disimpan ke `data/settings.json` sehingga tidak mengubah perilaku bot.

**Enam halaman**
| Halaman | Isi |
| :--- | :--- |
| **Ringkasan** | Status bot (latency, uptime, prefix), statistik kamus, aksi cepat, daftar server, dan aktivitas terkini |
| **Kamus** | Jelajah/cari seluruh kamus (`150.000+` kata) dengan mode awalan/akhiran/mengandung — kosongkan query untuk melihat semua kata. Urutan `A–Z`/Terpendek/Terpanjang/Tersulit, paginasi, hapus banyak kata lewat checkbox, dan cek 1 kata (lokal vs API) |
| **Tambah Kata** | Tambah 1 kata, tempel massal dengan **Periksa dulu** (pratinjau baru/duplikat/tidak valid) lalu **Simpan ke kamus**, plus kotak hapus kata massal |
| **Penalaan** | Semua setting bot: pencarian, prefix command, API validasi, konverter foto (aktif/nonaktif, batas MB, kualitas), `26` bobot kesulitan per huruf (`0–999`), warna & teks embed Discord, host/port dashboard, dan tombol kembali ke bawaan |
| **Channel Pribadi** | Daftar dan hapus channel pribadi milik user (`data/user_channels.json`) |
| **Log & Aktivitas** | Ekor `bot.log` (dengan auto-refresh) dan feed aktivitas dashboard |

**Cara perubahan kata disimpan**
Perubahan kecil (maks. `12` kata sekaligus) dieksekusi satu per satu lewat Rust FFI; batch lebih besar menulis ulang `data/kamus.json` secara atomik lewat file sementara. Entri non-`a–z` di file kamus (saat ini `663`) tetap dipertahankan saat penulisan ulang.

---

<a id="english"></a>

## English

[Kembali ke Bahasa Indonesia](#sambung-kata-helper--discord-bot)

A fast Discord bot for the **Sambung Kata** (Indonesian word-chain) game, powered by a native **Rust** search core (`sambung_kata_rs.dll`, with automatic Python fallback if the DLL is unavailable).

### Key Features
- **Fast Multi-Letter Search**: Supports single or multi-letter queries (e.g. `k`, `ks`, `ng`, `str`) using a pre-indexed Rust core (`150,000+` words).
- **3 Search Modes**:
  - **Awalan** (`prefix`) — words starting with the query
  - **Akhiran** (`suffix`) — words ending with the query
  - **Mengandung** (`contains`) — words containing the query anywhere
- **Inline Shortcuts**: Type `awalan:ks`, `akhiran:ng`, or `cari:ks` directly in chat.
- **4 Sort Orders**: `A–Z`, `Terpendek` (shortest), `Terpanjang` (longest), and `Tersulit` (hardest ending letters: `X, Q, Z, V, F, W, Y, K, J`).
- **Clean Top-to-Bottom Output + Pagination**: Displays `24` words per page with `◀️ Sebelumnya` and `Berikutnya ▶️` buttons.
- **Per-User Settings**: Each user has independent settings via `/pengaturan`, `!pengaturan`, or the **Mulai pencarian** button.
- **Private Channels**: Users can create and delete their own private bot channel (`/buat-channel`, `/hapus-channel`, `!buatchannel`, `!hapuschannel`, or button).
- **Add Words**: Users can add 1 new word (`a–z` only, no spaces/numbers/symbols, duplicate-checked) via `/tambah-kata` or `!tambah`.
- **Photo Converter**: Attach/reply an image then `!convert <format>`. Input: JPG, JPEG, PNG, WEBP, GIF, AVIF, HEIC, HEIF, BMP, TIFF, SVG, ICO, APNG, JFIF. Output: JPG, PNG, WEBP, GIF, AVIF, BMP, TIFF, ICO. Text-prefix only — no slash command.
- **Owner Web Dashboard**: A browser admin panel embedded in the bot process — manage the dictionary, settings, and private channels live without restarting (see [Web Dashboard](#web-dashboard-owner-panel)).
- **Windows System Tray Launcher**: Run `sh.bat` to choose between **Terminal** mode or **System Tray** mode (`tray.py`), or open the dashboard straight from the tray menu.

### Commands
| Command | Description |
| :--- | :--- |
| `/pengaturan` / `!pengaturan` | Open your personal search settings panel |
| `/buat-channel` / `!buatchannel` | Create a private channel for using the bot |
| `/hapus-channel` / `!hapuschannel` | Delete your private channel |
| `/tambah-kata` / `!tambah <word>` | Add 1 new word (`a–z`) to the dictionary |
| `!cek <word>` | Check if a word exists in local dictionary & API |
| `!convert <format>` + image | Convert a photo to `jpg/png/webp/gif/avif/bmp/tiff/ico` (aliases `!konvert`, `!convertfoto`, `!ubahformat`, `!toimg`) |
| `!reload` | Reload `data/kamus.json` (requires *Manage Messages*) |
| `!sync` | Sync slash commands to the current server (requires *Manage Server*) |

### Setup & Installation
Requires **Python 3.11+**.

1. **Install Python dependencies:**
   ```powershell
   pip install -r requirements.txt
   ```
2. **Configure Discord Bot:**
   - Create an application & bot in the [Discord Developer Portal](https://discord.com/developers/applications).
   - Enable **Message Content Intent** under the **Bot** tab.
   - Invite the bot with `bot` + `applications.commands` scopes and permissions:
     - `View Channels`, `Send Messages`, `Embed Links`, `Read Message History`
     - `Manage Channels` *(optional, required for `/buat-channel` & `/hapus-channel`)*
3. **Create `.env`:**
   Copy `.env.example` to `.env` and fill in:
   ```env
   DISCORD_TOKEN=your_bot_token
   CHANNEL_ID=main_channel_id
   ```
   > **Warning:** Never commit or share your `.env` file.

### (Optional) Rebuild Rust Core
A prebuilt `sambung_kata_rs.dll` for Windows x64 is included. To rebuild from source (requires [Rust](https://rustup.rs/)):
```powershell
cd rust_core
cargo build --release
copy target\release\sambung_kata_rs.dll ..\sambung_kata_rs.dll
```
A rebuild is required for full dashboard support in the Rust core: the new FFI exports `sk_remove_word` (word deletion), `sk_set_weights` (live "Tersulit" difficulty weights), and `sk_extra_count`, plus empty-query support in `sk_search_page` for browsing the whole dictionary. An older DLL is still safe: missing symbols are detected at load time, and the affected dashboard features report themselves as unavailable instead of crashing the bot.

### Running the Bot
- **Using the launcher (`sh.bat`):**
  ```powershell
  .\sh.bat
  ```
  Choose `[1]` for direct terminal, `[2]` for Windows system tray, or `[3]` to stop the background bot.
- **Directly with Python:**
  ```powershell
  python bot.py
  ```

### Web Dashboard (Owner Panel)
A small aiohttp web server **embedded in the bot process**: it starts automatically when the bot starts, and every setting or word change applies **live without restarting the bot**. No new Python dependencies — `aiohttp` was already required.

**Access & security**
- By default it listens on `http://127.0.0.1:8787` (localhost only). If the port is taken, up to 12 consecutive ports are tried.
- Login requires a token. Resolution order: `DASHBOARD_TOKEN` env var → an existing `data/.dashboard_token` file → a newly generated random token (`secrets.token_urlsafe(18)`) written to `data/.dashboard_token`.
- The URL and token are printed to the console on every start. Keep the token private and never commit `data/.dashboard_token`.
- Settings persist to `data/settings.json`. Dashboard host/port can be changed in the **Penalaan** view (port `1024–65535`) and take effect after the bot restarts.
- Shortcut: pick `[4] Buka dashboard di browser` in `sh.bat`, or **Buka Dashboard** in the tray menu. The address is read from `data/.dashboard_url`, written by the bot at startup, so it stays correct even when the port shifts.

**Light / dark theme**
On first load the dashboard follows the OS light/dark setting. The **☾ Gelap** / **☀ Terang** button at the top right (also shown on the login screen) switches it manually, and the choice is kept in this browser via `localStorage` — it is not written to `data/settings.json`, so it never changes the bot's behaviour.

**The six views**
| View | Contents |
| :--- | :--- |
| **Ringkasan** (Overview) | Bot status (latency, uptime, prefix), dictionary stats, quick actions, guild list, and recent activity |
| **Kamus** (Dictionary) | Browse/search the whole dictionary (`150,000+` words) by prefix/suffix/contains — leave the query empty to browse everything. `A–Z`/shortest/longest/hardest sorting, pagination, checkbox multi-delete, and a single-word check (local vs API) |
| **Tambah Kata** (Add Words) | Single-word add, bulk paste with a **Periksa dulu** preview (new/duplicate/invalid) before **Simpan ke kamus**, plus a bulk delete box |
| **Penalaan** (Tuning) | Every bot setting: search, command prefix, validation API, photo converter (on/off, size limit, quality), the `26` per-letter difficulty weights (`0–999`), Discord embed colors & texts, dashboard host/port, and a reset-to-default button |
| **Channel Pribadi** (Private Channels) | List and delete per-user private channels (`data/user_channels.json`) |
| **Log & Aktivitas** (Logs) | Tail of `bot.log` (with auto-refresh) and the dashboard activity feed |

**How word changes are saved**
Small edits (up to `12` words at once) go through the Rust FFI one word at a time; larger batches rewrite `data/kamus.json` atomically via a temp file. The non-`a–z` entries in the dictionary file (`663` currently) are preserved by that rewrite.
