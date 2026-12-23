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
- **System Tray Launcher**: Jalankan lewat `sh.bat` untuk memilih mode **Terminal** atau **System Tray** (`tray.py`).

### Daftar Command
| Command | Fungsi |
| :--- | :--- |
| `/pengaturan` / `!pengaturan` | Buka panel pengaturan pencarian pribadi |
| `/buat-channel` / `!buatchannel` | Buat channel pribadi untuk memakai bot |
| `/hapus-channel` / `!hapuschannel` | Hapus channel pribadi milik sendiri |
| `/tambah-kata` / `!tambah <kata>` | Tambah 1 kata baru ke kamus (`a–z`) |
| `!cek <kata>` | Cek apakah kata ada di kamus lokal & API |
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
- **Windows System Tray Launcher**: Run `sh.bat` to choose between **Terminal** mode or **System Tray** mode (`tray.py`).

### Commands
| Command | Description |
| :--- | :--- |
| `/pengaturan` / `!pengaturan` | Open your personal search settings panel |
| `/buat-channel` / `!buatchannel` | Create a private channel for using the bot |
| `/hapus-channel` / `!hapuschannel` | Delete your private channel |
| `/tambah-kata` / `!tambah <word>` | Add 1 new word (`a–z`) to the dictionary |
| `!cek <word>` | Check if a word exists in local dictionary & API |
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
