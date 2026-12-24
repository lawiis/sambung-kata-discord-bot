import asyncio
import ctypes
import io
import json
import math
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Optional

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

import dashboard
import image_studio
from config import DEFAULT_WEIGHTS, get_settings

load_dotenv()

TOKEN = os.getenv("DISCORD_TOKEN", "").strip()
CHANNEL_ID = int(os.getenv("CHANNEL_ID", "0") or 0)
DATA_FILE = Path(os.getenv("DICTIONARY_FILE", "data/kamus.json"))
USER_CHANNELS_FILE = Path(os.getenv("USER_CHANNELS_FILE", "data/user_channels.json"))
LOG_FILE = Path("bot.log")

VALID_MODES = {
    "prefix": "Awalan",
    "suffix": "Akhiran",
    "contains": "Mengandung",
}
VALID_SORTS = {
    "az": "A–Z",
    "short": "Terpendek",
    "long": "Terpanjang",
    "hard": "Tersulit",
}
INLINE_MODE_ALIASES = {
    "awal": "prefix",
    "awalan": "prefix",
    "prefix": "prefix",
    "akhir": "suffix",
    "akhiran": "suffix",
    "suffix": "suffix",
    "cari": "contains",
    "mengandung": "contains",
    "contains": "contains",
}

START_TIME = time.time()


def cfg() -> dict[str, Any]:
    return get_settings()


def api_url() -> str:
    return cfg()["api_url"]


def page_size() -> int:
    return cfg()["page_size"]


def default_state() -> dict[str, str]:
    settings = cfg()
    return {"mode": settings["default_mode"], "sort": settings["default_sort"]}


def difficulty_weights() -> dict[str, int]:
    return cfg()["difficulty_weights"]


def embed_color(kind: str) -> discord.Color:
    hex_value = cfg()["embed"][f"{kind}_color"]
    return discord.Color(int(hex_value.lstrip("#"), 16))


# Per-user state and user-created channels.
sessions: dict[int, dict] = {}
user_channels: dict[int, int] = {}
words: list[str] = []
word_set: set[str] = set()
dict_lock = asyncio.Lock()
write_lock = __import__("threading").Lock()

MODE_TO_INT = {"prefix": 0, "suffix": 1, "contains": 2}
SORT_TO_INT = {"az": 0, "short": 1, "long": 2, "hard": 3}

RUST_DLL_PATH = Path(__file__).resolve().parent / "sambung_kata_rs.dll"


def _bind(lib, name: str, argtypes: list, restype):
    """Ambil simbol opsional dari DLL. DLL lama tanpa simbol ini tetap bisa dipakai."""
    try:
        fn = getattr(lib, name)
    except AttributeError:
        return None
    fn.argtypes = argtypes
    fn.restype = restype
    return fn


def _load_rust_core():
    if not RUST_DLL_PATH.exists():
        return None
    try:
        lib = ctypes.CDLL(str(RUST_DLL_PATH))
        lib.sk_load.argtypes = [ctypes.c_char_p]
        lib.sk_load.restype = ctypes.c_int64
        lib.sk_count.argtypes = []
        lib.sk_count.restype = ctypes.c_int64
        lib.sk_contains.argtypes = [ctypes.c_char_p]
        lib.sk_contains.restype = ctypes.c_int32
        lib.sk_search_page.argtypes = [
            ctypes.c_char_p,
            ctypes.c_int32,
            ctypes.c_int32,
            ctypes.c_size_t,
            ctypes.c_size_t,
            ctypes.POINTER(ctypes.c_size_t),
        ]
        lib.sk_search_page.restype = ctypes.c_void_p
        lib.sk_add_word.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        lib.sk_add_word.restype = ctypes.c_int32
        lib.sk_free_str.argtypes = [ctypes.c_void_p]
        lib.sk_free_str.restype = None

        _rust_ext["remove_word"] = _bind(
            lib, "sk_remove_word", [ctypes.c_char_p, ctypes.c_char_p], ctypes.c_int32
        )
        _rust_ext["set_weights"] = _bind(lib, "sk_set_weights", [ctypes.c_char_p], ctypes.c_int32)
        _rust_ext["extra_count"] = _bind(lib, "sk_extra_count", [], ctypes.c_int64)
        return lib
    except OSError as exc:
        print(f"[WARN] Gagal memuat Rust core ({exc}), fallback ke Python.")
        return None


_rust_ext: dict[str, Any] = {}
_rust = _load_rust_core()


def word_count() -> int:
    if _rust is not None:
        return int(_rust.sk_count())
    return len(words)


def word_exists(word: str) -> bool:
    if _rust is not None:
        return bool(_rust.sk_contains(word.encode("utf-8")))
    return word in word_set


def load_dictionary() -> int:
    global words, word_set
    if _rust is not None:
        count = int(_rust.sk_load(str(DATA_FILE).encode("utf-8")))
        if count < 0:
            raise ValueError("Gagal membaca kamus di Rust core.")
        return count

    if not DATA_FILE.exists():
        words, word_set = [], set()
        return 0

    raw = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    if isinstance(raw, dict):
        raw = raw.get("kata", [])
    if not isinstance(raw, list):
        raise ValueError("Format kamus.json harus berupa array kata atau object dengan key 'kata'.")

    cleaned = {
        str(item).strip().lower()
        for item in raw
        if isinstance(item, str) and re.fullmatch(r"[a-z]+", item.strip().lower())
    }
    words = sorted(cleaned)
    word_set = cleaned
    return len(words)


async def add_word_to_dictionary(raw_input: str) -> tuple[bool, str]:
    text = raw_input.strip().lower()
    if not text:
        return False, "Masukkan 1 kata yang ingin ditambahkan."
    if len(text.split()) > 1:
        return False, "Tidak boleh lebih dari 1 kata."
    if not re.fullmatch(r"[a-z]+", text):
        return False, "Hanya boleh 1 kata huruf a–z tanpa angka, spasi, atau simbol."

    async with dict_lock:
        if _rust is not None:
            rc = int(_rust.sk_add_word(str(DATA_FILE).encode("utf-8"), text.encode("utf-8")))
            if rc == 0:
                return False, f"Kata **{text}** sudah ada di kamus."
            if rc == -1:
                return False, "Hanya boleh 1 kata huruf a–z tanpa angka, spasi, atau simbol."
            if rc < 0:
                return False, "Gagal menyimpan kata ke kamus."
            return True, f"Kata **{text}** ditambahkan ke kamus (total aktif: **{word_count():,}** kata)."

        if text in word_set:
            return False, f"Kata **{text}** sudah ada di kamus."

        raw_items: list[str] = []
        if DATA_FILE.exists():
            raw = json.loads(DATA_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                raw = raw.get("kata", [])
            if isinstance(raw, list):
                raw_items = [str(item).strip().lower() for item in raw if isinstance(item, str) and item.strip()]

        merged = sorted(set(raw_items) | word_set | {text})
        DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({"kata": merged}, indent=2, ensure_ascii=False)
        DATA_FILE.write_bytes(payload.encode("utf-8"))

        word_set.add(text)
        words.append(text)
        words.sort()

    return True, f"Kata **{text}** ditambahkan ke kamus (total aktif: **{len(words):,}** kata)."


BULK_THRESHOLD = 12


def classify_words(candidates: list[str]) -> dict[str, list[str]]:
    """Pisahkan kandidat jadi valid/baru, duplikat, dan tidak valid — tanpa menyimpan apa pun."""
    fresh: list[str] = []
    duplicates: list[str] = []
    invalid: list[str] = []
    seen: set[str] = set()

    for candidate in candidates:
        word = candidate.strip().lower()
        if word in seen:
            continue
        seen.add(word)
        if not re.fullmatch(r"[a-z]+", word):
            invalid.append(candidate)
        elif word_exists(word):
            duplicates.append(word)
        else:
            fresh.append(word)

    return {"fresh": fresh, "duplicates": duplicates, "invalid": invalid}


def _rewrite_kamus_file(add: set[str], remove: set[str]) -> None:
    """Tulis ulang kamus.json secara atomik, lalu biarkan pemanggil memuat ulang index."""
    with write_lock:
        entries: list[str] = []
        if DATA_FILE.exists():
            raw = json.loads(DATA_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                raw = raw.get("kata", [])
            if isinstance(raw, list):
                entries = [str(item) for item in raw if isinstance(item, str)]

        valid: set[str] = set()
        extras: set[str] = set()
        for entry in entries:
            word = entry.strip().lower()
            if not word:
                continue
            (valid if re.fullmatch(r"[a-z]+", word) else extras).add(word)

        # Entri non-[a-z] (mis. "abrit-abritan") dilestarikan, sama seperti perilaku Rust core.
        merged = sorted((valid | add) - remove | extras)
        DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = DATA_FILE.parent / f"{DATA_FILE.name}.tmp"
        # write_bytes dipakai agar LF tidak diterjemahkan jadi CRLF oleh Windows.
        payload = json.dumps({"kata": merged}, indent=2, ensure_ascii=False)
        tmp.write_bytes(payload.encode("utf-8"))
        tmp.replace(DATA_FILE)


async def apply_word_changes(add: list[str], remove: list[str]) -> dict[str, Any]:
    """Tambah/hapus kata secara massal. Memilih jalur tercepat sesuai banyaknya perubahan."""
    started = time.perf_counter()
    loop = asyncio.get_running_loop()
    add_set = {w for w in add if re.fullmatch(r"[a-z]+", w)}
    remove_set = {w for w in remove if re.fullmatch(r"[a-z]+", w)}
    rejected = sorted({w for w in list(add) + list(remove) if not re.fullmatch(r"[a-z]+", w)})
    report: dict[str, Any] = {
        "added": [],
        "duplicates": [],
        "removed": [],
        "missing": [],
        "rejected": rejected,
    }

    if not add_set and not remove_set:
        report["total"] = word_count()
        report["ms"] = round((time.perf_counter() - started) * 1000, 1)
        return report

    path = str(DATA_FILE).encode("utf-8")
    remove_fn = _rust_ext.get("remove_word")
    incremental = (
        _rust is not None
        and len(add_set) + len(remove_set) <= BULK_THRESHOLD
        and (not remove_set or remove_fn is not None)
    )

    if incremental:
        for word in sorted(add_set):
            rc = int(await loop.run_in_executor(None, _rust.sk_add_word, path, word.encode("utf-8")))
            if rc == 1:
                report["added"].append(word)
            elif rc == 0:
                report["duplicates"].append(word)
            else:
                raise RuntimeError(f"Gagal menambahkan kata `{word}` (kode {rc}).")
        for word in sorted(remove_set):
            rc = int(await loop.run_in_executor(None, remove_fn, path, word.encode("utf-8")))
            if rc == 1:
                report["removed"].append(word)
            elif rc == 0:
                report["missing"].append(word)
            else:
                raise RuntimeError(f"Gagal menghapus kata `{word}` (kode {rc}).")
    else:
        for word in sorted(add_set):
            (report["added"] if not word_exists(word) else report["duplicates"]).append(word)
        for word in sorted(remove_set):
            (report["removed"] if word_exists(word) else report["missing"]).append(word)

        pending_add = set(report["added"])
        pending_remove = set(report["removed"])
        await loop.run_in_executor(None, _rewrite_kamus_file, pending_add, pending_remove)
        await loop.run_in_executor(None, load_dictionary)

    report["total"] = word_count()
    report["ms"] = round((time.perf_counter() - started) * 1000, 1)
    return report


def push_weights(weights: dict[str, int]) -> bool:
    """Kirim bobot 'Tersulit' ke Rust core supaya kedua engine sepakat."""
    fn = _rust_ext.get("set_weights")
    if _rust is None or fn is None:
        return False
    spec = ",".join(f"{letter}:{value}" for letter, value in sorted(weights.items()))
    return int(fn(spec.encode("utf-8"))) >= 0


def apply_runtime_settings() -> None:
    """Terapkan bagian setting yang butuh aksi di sisi bot (bukan cuma dibaca ulang)."""
    settings = cfg()
    push_weights(settings["difficulty_weights"])
    try:
        bot.command_prefix = commands.when_mentioned_or(settings["command_prefix"])
    except NameError:
        pass


def dictionary_stats() -> dict[str, Any]:
    extra_fn = _rust_ext.get("extra_count")
    if _rust is not None and extra_fn is not None:
        extras = int(extra_fn())
    else:
        extras = max(0, len(raw_entry_count()) - word_count())
    return {
        "active": word_count(),
        "extras": extras,
        "engine": "Rust" if _rust is not None else "Python",
        "file": str(DATA_FILE),
        "file_bytes": DATA_FILE.stat().st_size if DATA_FILE.exists() else 0,
        "weights_live": _rust_ext.get("set_weights") is not None,
        "remove_supported": _rust_ext.get("remove_word") is not None,
    }


def raw_entry_count() -> int:
    if not DATA_FILE.exists():
        return 0
    try:
        raw = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    if isinstance(raw, dict):
        raw = raw.get("kata", [])
    return len(raw) if isinstance(raw, list) else 0


def load_user_channels() -> None:
    global user_channels
    if not USER_CHANNELS_FILE.exists():
        user_channels = {}
        return
    try:
        raw = json.loads(USER_CHANNELS_FILE.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            user_channels = {int(k): int(v) for k, v in raw.items()}
    except (ValueError, OSError):
        user_channels = {}


def save_user_channels() -> None:
    USER_CHANNELS_FILE.parent.mkdir(parents=True, exist_ok=True)
    payload = {str(k): v for k, v in user_channels.items()}
    USER_CHANNELS_FILE.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def is_allowed_channel(channel_id: int) -> bool:
    return channel_id == CHANNEL_ID or channel_id in user_channels.values()


def get_user_state(user_id: int) -> dict:
    return sessions.setdefault(user_id, default_state())


def parse_query(raw_content: str, default_mode: str) -> Optional[tuple[str, str]]:
    settings = cfg()
    min_len = settings["min_query_length"]
    text = raw_content.strip().lower()
    if ":" in text:
        prefix, _, rest = text.partition(":")
        mode = INLINE_MODE_ALIASES.get(prefix.strip())
        query = rest.strip()
        if mode and re.fullmatch(rf"[a-z]{{{min_len},}}", query):
            return mode, query
        return None

    if re.fullmatch(rf"[a-z]{{{min_len},}}", text):
        return default_mode, text
    return None


def find_words(query: str, mode: str, sorting: str) -> list[str]:
    q = query.lower().strip()
    if not q or not re.fullmatch(r"[a-z]+", q):
        return []

    if mode == "prefix":
        found = [w for w in words if w.startswith(q)]
    elif mode == "suffix":
        found = [w for w in words if w.endswith(q)]
    elif mode == "contains":
        found = [w for w in words if q in w]
    else:
        found = []

    # Urutan "Tersulit" memprioritaskan huruf akhir yang jarang jadi sambungan.
    found.sort(key=sort_key(sorting), reverse=sorting == "hard")
    return found


def _rust_search_page(q: str, mode: str, sorting: str, offset: int, limit: int) -> tuple[list[str], int]:
    total_out = ctypes.c_size_t(0)
    ptr = _rust.sk_search_page(
        q.encode("utf-8"),
        MODE_TO_INT.get(mode, 0),
        SORT_TO_INT.get(sorting, 0),
        max(0, offset),
        limit,
        ctypes.byref(total_out),
    )
    if not ptr:
        return [], 0
    try:
        raw_bytes = ctypes.cast(ptr, ctypes.c_char_p).value or b""
        text = raw_bytes.decode("utf-8", errors="ignore")
        return (text.split("\n") if text else []), int(total_out.value)
    finally:
        _rust.sk_free_str(ptr)


def find_words_page(
    query: str,
    mode: str,
    sorting: str,
    page: int,
    per_page: Optional[int] = None,
) -> tuple[list[str], int]:
    limit = per_page if per_page is not None else page_size()
    q = query.lower().strip()
    if not q or not re.fullmatch(r"[a-z]+", q):
        return [], 0

    if _rust is not None:
        return _rust_search_page(q, mode, sorting, max(0, page) * limit, limit)

    all_results = find_words(q, mode, sorting)
    start = max(0, page) * limit
    return all_results[start : start + limit], len(all_results)


def sort_key(sorting: str):
    weights = difficulty_weights()
    if sorting == "short":
        return lambda w: (len(w), w)
    if sorting == "long":
        return lambda w: (-len(w), w)
    if sorting == "hard":
        return lambda w: (weights.get(w[-1], 0), len(w), w)
    return lambda w: w


def browse_words_page(
    query: str,
    mode: str,
    sorting: str,
    page: int,
    per_page: int,
) -> tuple[list[str], int]:
    """Pencarian untuk dashboard: query kosong berarti jelajahi seluruh kamus."""
    q = (query or "").strip().lower()
    if q and not re.fullmatch(r"[a-z]+", q):
        return [], 0
    if q or _rust is not None:
        if _rust is not None:
            return _rust_search_page(q, mode, sorting, max(0, page) * per_page, per_page)
        return find_words_page(q, mode, sorting, page, per_page)

    ordered = sorted(words, key=sort_key(sorting), reverse=sorting == "hard")
    start = max(0, page) * per_page
    return ordered[start : start + per_page], len(ordered)


async def validate_word(word: str) -> Optional[bool]:
    """Optional exact-word validation through the documented API."""
    settings = cfg()
    if not settings["api_validation"]:
        return None
    timeout = aiohttp.ClientTimeout(total=8)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(settings["api_url"], params={"text": word}) as response:
                response.raise_for_status()
                payload = await response.json()
                return payload.get("hasil") == "ADA"
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
        return None


def make_panel_embed(user: discord.abc.User, state: dict) -> discord.Embed:
    text = cfg()["embed"]
    mode = VALID_MODES[state["mode"]]
    sorting = VALID_SORTS[state["sort"]]
    embed = discord.Embed(
        title=text["panel_title"],
        description=text["panel_description"],
        color=embed_color("panel"),
    )
    embed.add_field(name="Mode", value=mode, inline=True)
    embed.add_field(name="Urutan", value=sorting, inline=True)
    embed.add_field(name="Database lokal", value=f"{word_count():,} kata", inline=True)
    credit = text["footer_credit"].strip()
    footer = f"{credit} · Pengaturan milik {user.display_name}" if credit else f"Pengaturan ini milik {user.display_name}"
    embed.set_footer(text=footer[:2000])
    return embed


def make_result_embed(
    state: dict,
    mode_key: str,
    query: str,
    shown: list[str],
    total: int,
    page: int = 0,
) -> discord.Embed:
    text = cfg()["embed"]
    per_page = page_size()
    mode = VALID_MODES[mode_key]
    sorting = VALID_SORTS[state["sort"]]
    total_pages = max(1, (total + per_page - 1) // per_page)
    page = max(0, min(page, total_pages - 1))
    title = text["result_title"].format(mode=mode.lower(), query=query)[:256]

    header = f"Urutan: **{sorting}** · Ditemukan: **{total:,}** kata"
    if not total or not shown:
        embed = discord.Embed(
            title=title,
            description=f"{header}\n\nTidak ada kata yang cocok di database lokal.",
            color=embed_color("empty"),
        )
        embed.set_footer(text=text["empty_hint"][:2000])
        return embed

    start = page * per_page
    lines = [f"`{i:02}`  `{word}`" for i, word in enumerate(shown, start + 1)]

    # Jaga panjang description agar selalu di bawah batas 4096 karakter Discord.
    body_lines: list[str] = []
    char_count = len(header) + 2
    for line in lines:
        if char_count + len(line) + 1 > 3900:
            break
        body_lines.append(line)
        char_count += len(line) + 1

    embed = discord.Embed(
        title=title,
        description=f"{header}\n\n" + "\n".join(body_lines),
        color=embed_color("result"),
    )
    end = start + len(body_lines)
    embed.set_footer(
        text=f"Halaman {page + 1}/{total_pages} · Menampilkan {start + 1}–{end} dari {total:,} kata"
    )
    return embed


async def create_personal_channel(
    guild: discord.Guild,
    user: discord.Member,
    fallback_category: Optional[discord.CategoryChannel] = None,
) -> tuple[Optional[discord.TextChannel], str]:
    existing_id = user_channels.get(user.id)
    if existing_id:
        existing = guild.get_channel(existing_id)
        if isinstance(existing, discord.TextChannel):
            return existing, f"Kamu sudah punya channel pribadi: {existing.mention}"
        user_channels.pop(user.id, None)
        save_user_channels()

    main_channel = guild.get_channel(CHANNEL_ID) if CHANNEL_ID else None
    category = main_channel.category if isinstance(main_channel, discord.TextChannel) else fallback_category

    safe_name = re.sub(r"[^a-z0-9-]", "-", user.name.lower()).strip("-") or str(user.id)
    channel_name = f"sk-{safe_name}"[:95]

    overwrites: dict[discord.Role | discord.Member, discord.PermissionOverwrite] = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        user: discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            read_message_history=True,
        ),
    }
    if guild.me is not None:
        overwrites[guild.me] = discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            embed_links=True,
            read_message_history=True,
            manage_channels=True,
        )

    try:
        new_channel = await guild.create_text_channel(
            name=channel_name,
            category=category,
            overwrites=overwrites,
            topic=f"Channel pribadi Sambung Kata milik {user.display_name} ({user.id})",
            reason=f"Channel pribadi Sambung Kata diminta oleh {user}",
        )
    except discord.Forbidden:
        return None, "Bot tidak punya izin **Manage Channels** untuk membuat channel."
    except discord.HTTPException as exc:
        return None, f"Gagal membuat channel: `{exc}`"

    user_channels[user.id] = new_channel.id
    save_user_channels()

    state = get_user_state(user.id)
    try:
        await new_channel.send(
            content=f"Halo {user.mention}! Ini channel pribadi kamu untuk pakai bot Sambung Kata.",
            embed=make_panel_embed(user, state),
            view=SearchPanel(user.id),
        )
    except discord.HTTPException:
        pass

    return new_channel, f"Channel pribadi dibuat: {new_channel.mention}"


async def delete_personal_channel(guild: discord.Guild, user_id: int) -> tuple[bool, str]:
    channel_id = user_channels.get(user_id)
    if not channel_id:
        return False, "Kamu belum punya channel pribadi."

    channel = guild.get_channel(channel_id)
    user_channels.pop(user_id, None)
    save_user_channels()

    if not isinstance(channel, discord.TextChannel):
        return True, "Data channel pribadi dibersihkan (channel sudah tidak ada)."

    try:
        await channel.delete(reason=f"Dihapus oleh pemilik ({user_id})")
        return True, f"Channel `#{channel.name}` sudah dihapus."
    except discord.Forbidden:
        return False, "Bot tidak punya izin **Manage Channels** untuk menghapus channel."
    except discord.HTTPException as exc:
        return False, f"Gagal menghapus channel: `{exc}`"


class ResultView(discord.ui.View):
    def __init__(self, owner_id: int, state: dict, mode_key: str, query: str, total: int):
        super().__init__(timeout=300)
        self.owner_id = owner_id
        self.state = state.copy()
        self.mode_key = mode_key
        self.query = query
        self.total = total
        self.page = 0
        # Ukuran halaman dikunci saat view dibuat supaya navigasi tetap konsisten.
        self.per_page = page_size()
        self.total_pages = max(1, (total + self.per_page - 1) // self.per_page)
        self._sync_buttons()

    def _sync_buttons(self) -> None:
        self.prev_button.disabled = self.page <= 0
        self.next_button.disabled = self.page >= self.total_pages - 1

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(
                "Tombol navigasi ini milik pengirim pencarian.",
                ephemeral=True,
            )
            return False
        return True

    @discord.ui.button(label="◀️ Sebelumnya", style=discord.ButtonStyle.secondary)
    async def prev_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.page = max(0, self.page - 1)
        self._sync_buttons()
        shown, total = find_words_page(self.query, self.mode_key, self.state["sort"], self.page, self.per_page)
        embed = make_result_embed(self.state, self.mode_key, self.query, shown, total, self.page)
        await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label="Berikutnya ▶️", style=discord.ButtonStyle.secondary)
    async def next_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.page = min(self.total_pages - 1, self.page + 1)
        self._sync_buttons()
        shown, total = find_words_page(self.query, self.mode_key, self.state["sort"], self.page, self.per_page)
        embed = make_result_embed(self.state, self.mode_key, self.query, shown, total, self.page)
        await interaction.response.edit_message(embed=embed, view=self)


class SearchPanel(discord.ui.View):
    def __init__(self, owner_id: int):
        super().__init__(timeout=None)
        self.owner_id = owner_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(
                "Panel ini bukan milik sesi kamu. Gunakan `/pengaturan` atau klik **Mulai pencarian** untuk membuka pengaturan sendiri.",
                ephemeral=True,
            )
            return False
        return True

    @discord.ui.select(
        placeholder="Pilih mode pencarian",
        min_values=1,
        max_values=1,
        options=[
            discord.SelectOption(label="Awalan", value="prefix", description="Kata dimulai dengan kombinasi huruf ini"),
            discord.SelectOption(label="Akhiran", value="suffix", description="Kata diakhiri kombinasi huruf ini"),
            discord.SelectOption(label="Mengandung", value="contains", description="Kata mengandung kombinasi huruf ini"),
        ],
        custom_id="skh:mode",
    )
    async def mode_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        state = get_user_state(interaction.user.id)
        state["mode"] = select.values[0]
        await interaction.response.edit_message(embed=make_panel_embed(interaction.user, state), view=self)

    @discord.ui.select(
        placeholder="Pilih urutan hasil",
        min_values=1,
        max_values=1,
        options=[
            discord.SelectOption(label="A–Z", value="az"),
            discord.SelectOption(label="Terpendek", value="short", default=True),
            discord.SelectOption(label="Terpanjang", value="long"),
            discord.SelectOption(label="Tersulit", value="hard", description="Prioritaskan akhiran X, Q, Z, dan huruf sulit lainnya"),
        ],
        custom_id="skh:sort",
    )
    async def sort_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        state = get_user_state(interaction.user.id)
        state["sort"] = select.values[0]
        await interaction.response.edit_message(embed=make_panel_embed(interaction.user, state), view=self)

    @discord.ui.button(label="Ganti mode", style=discord.ButtonStyle.primary, custom_id="skh:toggle")
    async def toggle_mode(self, interaction: discord.Interaction, button: discord.ui.Button):
        state = get_user_state(interaction.user.id)
        order = list(VALID_MODES.keys())
        state["mode"] = order[(order.index(state["mode"]) + 1) % len(order)]
        await interaction.response.edit_message(embed=make_panel_embed(interaction.user, state), view=self)

    @discord.ui.button(label="Reset", style=discord.ButtonStyle.secondary, custom_id="skh:reset")
    async def reset(self, interaction: discord.Interaction, button: discord.ui.Button):
        sessions[interaction.user.id] = default_state()
        await interaction.response.edit_message(
            embed=make_panel_embed(interaction.user, sessions[interaction.user.id]),
            view=self,
        )


class InitialPanel(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Mulai pencarian", style=discord.ButtonStyle.success, custom_id="skh:start")
    async def start(self, interaction: discord.Interaction, button: discord.ui.Button):
        state = get_user_state(interaction.user.id)
        await interaction.response.send_message(
            embed=make_panel_embed(interaction.user, state),
            view=SearchPanel(interaction.user.id),
            ephemeral=True,
        )

    @discord.ui.button(label="Buat channel sendiri", style=discord.ButtonStyle.primary, custom_id="skh:create_channel")
    async def create_channel_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("Fitur ini hanya bisa dipakai di dalam server.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        fallback_cat = interaction.channel.category if isinstance(interaction.channel, discord.TextChannel) else None
        _, msg = await create_personal_channel(interaction.guild, interaction.user, fallback_cat)
        await interaction.followup.send(msg, ephemeral=True)


class DashboardBridge(dashboard.Bridge):
    """Jembatan antara server dashboard dan keadaan bot yang sedang hidup."""

    def word_count(self) -> int:
        return word_count()

    def stats(self) -> dict[str, Any]:
        return dictionary_stats()

    def browse(self, query: str, mode: str, sorting: str, page: int, size: int) -> tuple[list[str], int]:
        return browse_words_page(query, mode, sorting, page, size)

    def classify(self, candidates: list[str]) -> dict[str, list[str]]:
        return classify_words(candidates)

    def bot_status(self) -> dict[str, Any]:
        user = bot.user
        # bot.latency bisa inf/NaN sebelum koneksi gateway terbentuk; keduanya bukan JSON valid.
        latency = bot.latency
        return {
            "ready": bot.is_ready(),
            "name": str(user) if user else None,
            "id": user.id if user else None,
            "latency_ms": round(latency * 1000, 1) if math.isfinite(latency) else None,
            "uptime_s": int(time.time() - START_TIME),
            "prefix": cfg()["command_prefix"],
            "main_channel": CHANNEL_ID or None,
            "sessions": len(sessions),
            "guilds": [
                {"id": g.id, "name": g.name, "members": g.member_count}
                for g in bot.guilds
            ],
        }

    def list_channels(self) -> list[dict[str, Any]]:
        rows = []
        for user_id, channel_id in user_channels.items():
            channel = bot.get_channel(channel_id)
            member = bot.get_user(user_id)
            rows.append(
                {
                    "user_id": user_id,
                    "user_name": str(member) if member else None,
                    "channel_id": channel_id,
                    "channel_name": getattr(channel, "name", None),
                    "alive": isinstance(channel, discord.TextChannel),
                }
            )
        return sorted(rows, key=lambda r: r["user_name"] or str(r["user_id"]))

    def read_log(self, lines: int) -> str:
        if not LOG_FILE.exists():
            return ""
        try:
            with LOG_FILE.open("rb") as handle:
                handle.seek(0, os.SEEK_END)
                size = handle.tell()
                handle.seek(max(0, size - 256 * 1024))
                tail = handle.read().decode("utf-8", errors="replace")
        except OSError:
            return ""
        return "\n".join(tail.splitlines()[-max(1, min(lines, 2000)) :])

    def apply_settings(self) -> None:
        apply_runtime_settings()

    async def apply_changes(self, add: list[str], remove: list[str]) -> dict[str, Any]:
        return await apply_word_changes(add, remove)

    async def reload_dictionary(self) -> dict[str, Any]:
        started = time.perf_counter()
        loop = asyncio.get_running_loop()
        count = await loop.run_in_executor(None, load_dictionary)
        return {"count": count, "ms": round((time.perf_counter() - started) * 1000, 1)}

    async def check_word(self, word: str) -> dict[str, Any]:
        return {
            "word": word,
            "local": word_exists(word),
            "api": await validate_word(word),
        }

    async def drop_channel(self, user_id: int) -> dict[str, Any]:
        channel = bot.get_channel(user_channels.get(user_id, 0))
        guild = getattr(channel, "guild", None) or (bot.guilds[0] if bot.guilds else None)
        if guild is None:
            return {"ok": False, "message": "Bot belum tergabung di server mana pun."}
        ok, message = await delete_personal_channel(guild, user_id)
        return {"ok": ok, "message": message}


class SambungKataBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(
            command_prefix=commands.when_mentioned_or(get_settings()["command_prefix"]),
            intents=intents,
        )
        self.panel_sent = False
        self.commands_synced = False
        self.dashboard = None

    async def setup_hook(self) -> None:
        self.add_view(InitialPanel())
        load_user_channels()
        apply_runtime_settings()

        loop = asyncio.get_running_loop()
        try:
            count = await loop.run_in_executor(None, load_dictionary)
        except Exception as exc:
            count = 0
            print(f"[ERROR] Gagal membaca kamus: {exc}")
        else:
            engine = "Rust" if _rust is not None else "Python"
            print(f"Kamus siap: {count:,} kata aktif ({engine})")

        self.dashboard = await dashboard.start(DashboardBridge())

    async def close(self) -> None:
        if self.dashboard is not None:
            await dashboard.stop(self.dashboard)
            self.dashboard = None
        await super().close()


bot = SambungKataBot()


@bot.event
async def on_ready():
    engine = "Rust" if _rust is not None else "Python"
    print(f"Login sebagai {bot.user} | {word_count():,} kata dimuat ({engine})")

    if not bot.commands_synced:
        for guild in bot.guilds:
            try:
                bot.tree.copy_global_to(guild=guild)
                synced = await bot.tree.sync(guild=guild)
                print(f"Slash command disinkronkan ke {guild.name}: {len(synced)} command")
            except discord.HTTPException as exc:
                print(f"[WARN] Gagal sync slash command di {guild.name}: {exc}")
        bot.commands_synced = True

    if bot.panel_sent or not cfg()["auto_panel_on_ready"]:
        return

    if not CHANNEL_ID:
        print("[ERROR] CHANNEL_ID belum diisi di file .env")
        return
    channel = bot.get_channel(CHANNEL_ID)
    if channel is None:
        try:
            channel = await bot.fetch_channel(CHANNEL_ID)
        except discord.HTTPException as exc:
            print(f"[ERROR] Channel tidak ditemukan/tidak bisa diakses: {exc}")
            return

    try:
        await channel.send(
            embed=make_panel_embed(bot.user, default_state()),
            view=InitialPanel(),
        )
        bot.panel_sent = True
    except discord.Forbidden:
        print("[ERROR] Bot tidak punya izin Send Messages / Embed Links.")
    except discord.HTTPException as exc:
        print(f"[ERROR] Gagal mengirim panel: {exc}")


@bot.tree.command(name="pengaturan", description="Tampilkan panel pengaturan pencarian pribadi kamu")
async def slash_settings(interaction: discord.Interaction):
    state = get_user_state(interaction.user.id)
    await interaction.response.send_message(
        embed=make_panel_embed(interaction.user, state),
        view=SearchPanel(interaction.user.id),
        ephemeral=True,
    )


@bot.tree.command(name="buat-channel", description="Buat channel pribadi untuk memakai bot Sambung Kata")
async def slash_create_channel(interaction: discord.Interaction):
    if interaction.guild is None or not isinstance(interaction.user, discord.Member):
        await interaction.response.send_message("Command ini hanya bisa dipakai di dalam server.", ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True)
    fallback_cat = interaction.channel.category if isinstance(interaction.channel, discord.TextChannel) else None
    _, msg = await create_personal_channel(interaction.guild, interaction.user, fallback_cat)
    await interaction.followup.send(msg, ephemeral=True)


@bot.tree.command(name="hapus-channel", description="Hapus channel pribadi Sambung Kata milik kamu")
async def slash_delete_channel(interaction: discord.Interaction):
    if interaction.guild is None:
        await interaction.response.send_message("Command ini hanya bisa dipakai di dalam server.", ephemeral=True)
        return
    _, msg = await delete_personal_channel(interaction.guild, interaction.user.id)
    await interaction.response.send_message(msg, ephemeral=True)


@bot.tree.command(name="tambah-kata", description="Tambahkan 1 kata baru (hanya huruf a-z) ke kamus")
@app_commands.describe(kata="Masukkan 1 kata saja (hanya huruf a–z)")
async def slash_add_word(interaction: discord.Interaction, kata: str):
    _, msg = await add_word_to_dictionary(kata)
    await interaction.response.send_message(msg, ephemeral=True)


@bot.tree.command(name="bw", description="Edit foto menjadi hitam-putih bergaya film (B&W Studio)")
@app_commands.describe(foto="Foto yang mau diproses (JPG/PNG/WebP, maks 8 MB, maks 20 MP)")
async def slash_bw(interaction: discord.Interaction, foto: discord.Attachment):
    try:
        await image_studio.open_from_attachment(interaction, foto, ephemeral=True)
    except discord.HTTPException as exc:
        print(f"[WARN] B&W Studio gagal merespons interaksi: {exc}")


@bot.command(name="pengaturan", aliases=["setting", "settings", "set"])
async def settings_command(ctx: commands.Context):
    state = get_user_state(ctx.author.id)
    await ctx.reply(
        embed=make_panel_embed(ctx.author, state),
        view=SearchPanel(ctx.author.id),
        mention_author=False,
    )


@bot.command(name="buatchannel", aliases=["buat-channel", "channel"])
async def create_channel_command(ctx: commands.Context):
    if ctx.guild is None or not isinstance(ctx.author, discord.Member):
        await ctx.reply("Command ini hanya bisa dipakai di dalam server.", mention_author=False)
        return
    fallback_cat = ctx.channel.category if isinstance(ctx.channel, discord.TextChannel) else None
    _, msg = await create_personal_channel(ctx.guild, ctx.author, fallback_cat)
    await ctx.reply(msg, mention_author=False)


@bot.command(name="hapuschannel", aliases=["hapus-channel"])
async def delete_channel_command(ctx: commands.Context):
    if ctx.guild is None:
        await ctx.reply("Command ini hanya bisa dipakai di dalam server.", mention_author=False)
        return
    _, msg = await delete_personal_channel(ctx.guild, ctx.author.id)
    await ctx.reply(msg, mention_author=False)


@bot.command(name="tambah", aliases=["tambahkata", "tambah-kata", "add"])
async def add_word_command(ctx: commands.Context, *, kata: str = ""):
    _, msg = await add_word_to_dictionary(kata)
    await ctx.reply(msg, mention_author=False)


class ConverterUnavailable(RuntimeError):
    """Dilempar saat format butuh library tambahan yang belum terpasang."""


CONVERT_INPUT_FORMATS = {
    "jpg": "JPEG",
    "jpeg": "JPEG",
    "jfif": "JPEG",
    "png": "PNG",
    "apng": "PNG",
    "webp": "WEBP",
    "gif": "GIF",
    "avif": "AVIF",
    "heic": "HEIF",
    "heif": "HEIF",
    "bmp": "BMP",
    "tif": "TIFF",
    "tiff": "TIFF",
    "svg": "SVG",
    "ico": "ICO",
}
CONVERT_OUTPUT_FORMATS = {
    "jpg": "JPEG",
    "png": "PNG",
    "webp": "WEBP",
    "gif": "GIF",
    "avif": "AVIF",
    "bmp": "BMP",
    "tiff": "TIFF",
    "ico": "ICO",
}
# Nama PIL -> ekstensi file, dipakai saat menebak format dari isi file.
_PIL_TO_EXT = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp", "GIF": "gif", "AVIF": "avif",
               "BMP": "bmp", "TIFF": "tiff", "ICO": "ico", "HEIF": "heic", "HEIC": "heic"}
_heif_state = {"ready": False, "tried": False}


def _ensure_heif() -> bool:
    if _heif_state["tried"]:
        return _heif_state["ready"]
    _heif_state["tried"] = True
    try:
        import pillow_heif

        pillow_heif.register_heif_opener()
        _heif_state["ready"] = True
    except Exception:
        _heif_state["ready"] = False
    return _heif_state["ready"]


def _flatten_rgb(im, background: int = 255):
    from PIL import Image

    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        rgba = im.convert("RGBA")
        base = Image.new("RGBA", rgba.size, (background, background, background, 255))
        base.alpha_composite(rgba)
        return base.convert("RGB")
    return im.convert("RGB")


def _open_source_image(data: bytes, in_fmt: str):
    from PIL import Image

    if in_fmt == "SVG":
        try:
            from reportlab.graphics import renderPM
            from svglib.svglib import svg2rlg
        except ImportError as exc:
            raise ConverterUnavailable(
                "Format SVG butuh library tambahan: `pip install svglib rlPyCairo`."
            ) from exc
        try:
            drawing = svg2rlg(io.BytesIO(data))
            if drawing is None:
                raise ValueError("SVG tidak bisa dibaca.")
            raster = io.BytesIO()
            renderPM.drawToFile(drawing, raster, fmt="PNG")
            raster.seek(0)
        except ConverterUnavailable:
            raise
        except Exception as exc:
            raise ValueError(f"SVG gagal dirender: {exc}") from exc
        return Image.open(raster)

    if in_fmt == "HEIF" and not _ensure_heif():
        raise ConverterUnavailable(
            "Format HEIC/HEIF butuh library tambahan: `pip install pillow-heif`."
        )

    im = Image.open(io.BytesIO(data))
    im.load()
    return im


def _collect_frames(im):
    frames = []
    try:
        for i in range(im.n_frames):
            im.seek(i)
            frames.append((im.copy(), im.info.get("duration", 100)))
    finally:
        im.seek(0)
    return frames


def _probe_format(data: bytes) -> Optional[str]:
    """Tebak ekstensi format dari isi file, bukan dari nama file."""
    from PIL import Image

    try:
        im = Image.open(io.BytesIO(data))
        name = (im.format or "").upper()
    except Exception:
        return None
    return _PIL_TO_EXT.get(name)


def convert_image_bytes(data: bytes, in_fmt: str, out_ext: str, quality: int) -> bytes:
    """Konversi 1 gambar (blokir — jalankan di executor)."""
    from PIL import Image

    fmt = CONVERT_OUTPUT_FORMATS[out_ext]
    im = _open_source_image(data, in_fmt)
    animated = getattr(im, "is_animated", False) and getattr(im, "n_frames", 1) > 1
    buf = io.BytesIO()

    if animated and fmt in ("GIF", "WEBP", "PNG"):
        frames = _collect_frames(im)
        if fmt == "GIF":
            pages = [_flatten_rgb(f).convert("P", palette=Image.ADAPTIVE) for f, _ in frames]
            pages[0].save(
                buf, "GIF", save_all=True, append_images=pages[1:],
                duration=[d for _, d in frames], loop=0,
            )
        else:
            pages = [f.convert("RGBA") for f, _ in frames]
            kwargs = {"save_all": True, "append_images": pages[1:], "duration": [d for _, d in frames]}
            if fmt == "WEBP":
                kwargs.update(quality=quality, lossless=False)
            pages[0].save(buf, fmt, **kwargs)
        return buf.getvalue()

    if fmt == "JPEG":
        _flatten_rgb(im).save(buf, "JPEG", quality=quality, optimize=True)
    elif fmt == "PNG":
        im.convert("RGBA").save(buf, "PNG")
    elif fmt == "GIF":
        _flatten_rgb(im).convert("P", palette=Image.ADAPTIVE).save(buf, "GIF")
    elif fmt == "WEBP":
        im.convert("RGBA").save(buf, "WEBP", quality=quality)
    elif fmt == "AVIF":
        im.convert("RGBA").save(buf, "AVIF", quality=quality)
    elif fmt == "BMP":
        _flatten_rgb(im).save(buf, "BMP")
    elif fmt == "TIFF":
        mode = "RGBA" if im.mode in ("RGBA", "LA", "P") else "RGB"
        im.convert(mode).save(buf, "TIFF")
    elif fmt == "ICO":
        icon = im.convert("RGBA")
        icon.thumbnail((256, 256))
        icon.save(buf, "ICO", sizes=[(icon.width, icon.height)])
    return buf.getvalue()


def human_size(n: int) -> str:
    if n >= 1048576:
        return f"{n / 1048576:.2f} MB"
    return f"{max(1, n // 1024)} KB"


def _pick_image_attachment(message: discord.Message):
    for att in message.attachments:
        ext = Path(att.filename or "").suffix.lower().lstrip(".")
        if ext in CONVERT_INPUT_FORMATS or (att.content_type or "").startswith("image/"):
            return att
    return None


def _convert_usage(out_hint: str = "") -> str:
    lines = [
        "**Cara pakai:** kirim/reply gambar, lalu tulis "
        f"`{cfg()['command_prefix']}convert <format>` — contoh: `{cfg()['command_prefix']}convert webp`.",
        f"Format masuk: {', '.join(sorted(CONVERT_INPUT_FORMATS))}",
        f"Format keluar: {', '.join(sorted(CONVERT_OUTPUT_FORMATS))}",
    ]
    if out_hint:
        lines.insert(1, f"Format `{out_hint}` tidak dikenal.")
    return "\n".join(lines)


@bot.command(name="convert", aliases=["konvert", "convertfoto", "ubahformat", "toimg"])
async def convert_command(ctx: commands.Context, target: str = ""):
    settings = cfg()["converter"]
    if not settings["enabled"]:
        await ctx.reply("Fitur konverter foto sedang dimatikan dari dashboard.", mention_author=False)
        return

    out_ext = target.strip().lower().lstrip(".")
    if out_ext == "jpeg":
        out_ext = "jpg"
    if out_ext not in CONVERT_OUTPUT_FORMATS:
        await ctx.reply(_convert_usage(out_ext), mention_author=False)
        return

    attachment = _pick_image_attachment(ctx.message)
    if attachment is None and ctx.message.reference is not None and ctx.message.reference.message_id:
        try:
            referred = await ctx.channel.fetch_message(ctx.message.reference.message_id)
            attachment = _pick_image_attachment(referred)
        except discord.HTTPException:
            pass

    if attachment is None:
        await ctx.reply(_convert_usage() + "\n\nBot tidak menemukan gambar di pesan ini/ yang di-reply.", mention_author=False)
        return

    max_bytes = settings["max_mb"] * 1024 * 1024
    if attachment.size > max_bytes:
        await ctx.reply(
            f"Gambar terlalu besar: **{human_size(attachment.size)}** (maks {settings['max_mb']} MB).",
            mention_author=False,
        )
        return

    try:
        data = await attachment.read()
    except discord.HTTPException as exc:
        await ctx.reply(f"Gagal mengunduh gambar: `{exc}`", mention_author=False)
        return
    if len(data) > max_bytes:
        await ctx.reply(f"Gambar terlalu besar (maks {settings['max_mb']} MB).", mention_author=False)
        return

    ext = Path(attachment.filename or "").suffix.lower().lstrip(".")
    in_fmt = CONVERT_INPUT_FORMATS.get(ext)
    if in_fmt is None and ext not in ("heic", "heif"):
        # Ekstensi tidak dikenal — tebak dari isi file (SVG perlu ekstensi, tidak bisa ditebak PIL).
        _ensure_heif()
        try:
            probe = _probe_format(data)
        except Exception:
            probe = None
        in_fmt = CONVERT_INPUT_FORMATS.get(probe) if probe else None
    if in_fmt is None:
        await ctx.reply(_convert_usage(), mention_author=False)
        return

    try:
        out_bytes = await asyncio.get_running_loop().run_in_executor(
            None, convert_image_bytes, data, in_fmt, out_ext, settings["quality"]
        )
    except ConverterUnavailable as exc:
        await ctx.reply(str(exc), mention_author=False)
        return
    except Exception as exc:
        await ctx.reply(f"Konversi gagal: `{type(exc).__name__}: {exc}`"[:500], mention_author=False)
        return

    base = re.sub(r"[^\w\-]", "_", Path(attachment.filename or "gambar").stem).strip("_") or "gambar"
    filename = f"{base[:60]}.{out_ext}"
    dashboard.log_event(
        "convert",
        f"{ctx.author} · {in_fmt}→{out_ext.upper()} · {human_size(attachment.size)} → {human_size(len(out_bytes))}",
    )
    await ctx.reply(
        f"Selesai: **{in_fmt} → {out_ext.upper()}** · {human_size(attachment.size)} → {human_size(len(out_bytes))}",
        file=discord.File(io.BytesIO(out_bytes), filename=filename),
        mention_author=False,
    )


@bot.command(name="reload")
@commands.has_permissions(manage_messages=True)
async def reload_command(ctx: commands.Context):
    try:
        count = load_dictionary()
    except Exception as exc:
        await ctx.reply(f"Gagal memuat ulang kamus: `{exc}`", mention_author=False)
        return
    await ctx.reply(f"Kamus dimuat ulang: **{count:,}** kata.", mention_author=False)


@bot.command(name="cek")
async def check_word_command(ctx: commands.Context, kata: str = ""):
    target = kata.strip().lower()
    if not target or not re.fullmatch(r"[a-z]+", target):
        await ctx.reply("Masukkan kata huruf a–z, contoh: `@bot cek ksatria`.", mention_author=False)
        return

    in_local = word_exists(target)
    in_api = await validate_word(target)
    api_text = "ADA" if in_api is True else ("TIDAK ADA" if in_api is False else "Gagal cek API")
    await ctx.reply(
        f"**{target}** — Kamus lokal: **{'ADA' if in_local else 'TIDAK ADA'}** · API: **{api_text}**",
        mention_author=False,
    )


@bot.command(name="sync")
@commands.has_permissions(manage_guild=True)
async def sync_command(ctx: commands.Context):
    if ctx.guild is None:
        synced = await bot.tree.sync()
        await ctx.reply(f"Slash command global disinkronkan: **{len(synced)}** command.", mention_author=False)
        return
    bot.tree.copy_global_to(guild=ctx.guild)
    synced = await bot.tree.sync(guild=ctx.guild)
    await ctx.reply(f"Slash command disinkronkan ke server ini: **{len(synced)}** command.", mention_author=False)


@bot.event
async def on_message(message: discord.Message):
    if message.author.bot or message.guild is None:
        return

    ctx = await bot.get_context(message)
    if ctx.valid:
        await bot.invoke(ctx)
        return

    if not is_allowed_channel(message.channel.id):
        return

    state = get_user_state(message.author.id)
    parsed = parse_query(message.content, state["mode"])
    if parsed is None:
        if message.attachments:
            # Perintah dan pencarian teks sudah dicek duluan di atas; sisanya
            # hanya foto tanpa query → buka B&W Studio untuk uploader-nya.
            try:
                await image_studio.auto_open(message)
            except Exception as exc:
                print(f"[WARN] B&W Studio auto-detect gagal: {exc}")
        return

    if not word_count():
        await message.reply(
            "Database kamus belum tersedia. Isi `data/kamus.json` sesuai petunjuk di README, lalu restart bot.",
            mention_author=False,
        )
        return

    mode_key, query = parsed
    per_page = page_size()
    shown, total = find_words_page(query, mode_key, state["sort"], page=0, per_page=per_page)
    embed = make_result_embed(state, mode_key, query, shown, total, page=0)
    view = ResultView(message.author.id, state, mode_key, query, total) if total > per_page else None
    dashboard.log_event(
        "cari",
        f"{message.author} · {VALID_MODES[mode_key].lower()} `{query}` → {total:,} kata",
    )
    await message.reply(
        embed=embed,
        view=view,
        mention_author=False,
        allowed_mentions=discord.AllowedMentions.none(),
    )


if __name__ == "__main__":
    if not TOKEN:
        raise SystemExit("DISCORD_TOKEN belum diisi. Salin .env.example menjadi .env lalu isi token bot.")
    bot.run(TOKEN)
