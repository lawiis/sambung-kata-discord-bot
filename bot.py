import asyncio
import ctypes
import json
import os
import re
from pathlib import Path
from typing import Optional

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

load_dotenv()

TOKEN = os.getenv("DISCORD_TOKEN", "").strip()
CHANNEL_ID = int(os.getenv("CHANNEL_ID", "0") or 0)
DATA_FILE = Path(os.getenv("DICTIONARY_FILE", "data/kamus.json"))
USER_CHANNELS_FILE = Path(os.getenv("USER_CHANNELS_FILE", "data/user_channels.json"))
API_URL = "https://contek-sambung-kata.vercel.app/api/kamus"

PAGE_SIZE = 24
DEFAULT_STATE = {"mode": "prefix", "sort": "short"}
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
DIFFICULTY_WEIGHTS = {
    "x": 100,
    "q": 95,
    "z": 90,
    "v": 80,
    "w": 75,
    "f": 70,
    "y": 65,
    "k": 55,
    "j": 50,
}

# Per-user state and user-created channels.
sessions: dict[int, dict] = {}
user_channels: dict[int, int] = {}
words: list[str] = []
word_set: set[str] = set()
dict_lock = asyncio.Lock()

MODE_TO_INT = {"prefix": 0, "suffix": 1, "contains": 2}
SORT_TO_INT = {"az": 0, "short": 1, "long": 2, "hard": 3}

RUST_DLL_PATH = Path(__file__).resolve().parent / "sambung_kata_rs.dll"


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
        return lib
    except OSError as exc:
        print(f"[WARN] Gagal memuat Rust core ({exc}), fallback ke Python.")
        return None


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
        DATA_FILE.write_text(json.dumps({"kata": merged}, indent=2, ensure_ascii=False), encoding="utf-8")

        word_set.add(text)
        words.append(text)
        words.sort()

    return True, f"Kata **{text}** ditambahkan ke kamus (total aktif: **{len(words):,}** kata)."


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
    return sessions.setdefault(user_id, DEFAULT_STATE.copy())


def difficulty_score(word: str) -> tuple[int, int, str]:
    # Prioritaskan kata dengan huruf akhir yang jarang menjadi sambungan.
    return (DIFFICULTY_WEIGHTS.get(word[-1], 0), len(word), word)


def parse_query(raw_content: str, default_mode: str) -> Optional[tuple[str, str]]:
    text = raw_content.strip().lower()
    if ":" in text:
        prefix, _, rest = text.partition(":")
        mode = INLINE_MODE_ALIASES.get(prefix.strip())
        query = rest.strip()
        if mode and re.fullmatch(r"[a-z]+", query):
            return mode, query
        return None

    if re.fullmatch(r"[a-z]+", text):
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

    if sorting == "short":
        found.sort(key=lambda w: (len(w), w))
    elif sorting == "long":
        found.sort(key=lambda w: (-len(w), w))
    elif sorting == "hard":
        found.sort(key=difficulty_score, reverse=True)
    else:
        found.sort()
    return found


def find_words_page(query: str, mode: str, sorting: str, page: int, page_size: int = PAGE_SIZE) -> tuple[list[str], int]:
    q = query.lower().strip()
    if not q or not re.fullmatch(r"[a-z]+", q):
        return [], 0

    if _rust is not None:
        total_out = ctypes.c_size_t(0)
        offset = max(0, page) * page_size
        ptr = _rust.sk_search_page(
            q.encode("utf-8"),
            MODE_TO_INT.get(mode, 0),
            SORT_TO_INT.get(sorting, 0),
            offset,
            page_size,
            ctypes.byref(total_out),
        )
        if not ptr:
            return [], 0
        try:
            raw_bytes = ctypes.cast(ptr, ctypes.c_char_p).value or b""
            text = raw_bytes.decode("utf-8", errors="ignore")
            items = text.split("\n") if text else []
            return items, int(total_out.value)
        finally:
            _rust.sk_free_str(ptr)

    all_results = find_words(q, mode, sorting)
    start = max(0, page) * page_size
    return all_results[start : start + page_size], len(all_results)


async def validate_word(word: str) -> Optional[bool]:
    """Optional exact-word validation through the documented API."""
    timeout = aiohttp.ClientTimeout(total=8)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(API_URL, params={"text": word}) as response:
                response.raise_for_status()
                payload = await response.json()
                return payload.get("hasil") == "ADA"
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
        return None


def make_panel_embed(user: discord.abc.User, state: dict) -> discord.Embed:
    mode = VALID_MODES[state["mode"]]
    sorting = VALID_SORTS[state["sort"]]
    embed = discord.Embed(
        title="Sambung Kata Helper",
        description=(
            "Pilih mode dan urutan pencarian lewat menu di bawah.\n"
            "Setelah itu, kirim 1 atau lebih huruf di channel ini (contoh: `k`, `ks`, `ng`).\n"
            "Shortcut cepat: `awalan:ks`, `akhiran:ng`, `cari:ks`."
        ),
        color=discord.Color.blurple(),
    )
    embed.add_field(name="Mode", value=mode, inline=True)
    embed.add_field(name="Urutan", value=sorting, inline=True)
    embed.add_field(name="Database lokal", value=f"{word_count():,} kata", inline=True)
    embed.set_footer(text=f"Pengaturan ini milik {user.display_name}")
    return embed


def make_result_embed(
    state: dict,
    mode_key: str,
    query: str,
    shown: list[str],
    total: int,
    page: int = 0,
) -> discord.Embed:
    mode = VALID_MODES[mode_key]
    sorting = VALID_SORTS[state["sort"]]
    total_pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    page = max(0, min(page, total_pages - 1))

    header = f"Urutan: **{sorting}** · Ditemukan: **{total:,}** kata"
    if not total or not shown:
        embed = discord.Embed(
            title=f"Hasil {mode.lower()}: `{query}`",
            description=f"{header}\n\nTidak ada kata yang cocok di database lokal.",
            color=discord.Color.orange(),
        )
        embed.set_footer(text="Tips: coba mode Mengandung (cari:kata) atau periksa data/kamus.json.")
        return embed

    start = page * PAGE_SIZE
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
        title=f"Hasil {mode.lower()}: `{query}`",
        description=f"{header}\n\n" + "\n".join(body_lines),
        color=discord.Color.blurple(),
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
        self.total_pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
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
        shown, total = find_words_page(self.query, self.mode_key, self.state["sort"], self.page, PAGE_SIZE)
        embed = make_result_embed(self.state, self.mode_key, self.query, shown, total, self.page)
        await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label="Berikutnya ▶️", style=discord.ButtonStyle.secondary)
    async def next_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.page = min(self.total_pages - 1, self.page + 1)
        self._sync_buttons()
        shown, total = find_words_page(self.query, self.mode_key, self.state["sort"], self.page, PAGE_SIZE)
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
        sessions[interaction.user.id] = DEFAULT_STATE.copy()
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


class SambungKataBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(command_prefix=commands.when_mentioned_or("!"), intents=intents)
        self.panel_sent = False
        self.commands_synced = False

    async def setup_hook(self) -> None:
        self.add_view(InitialPanel())


bot = SambungKataBot()


@bot.event
async def on_ready():
    load_user_channels()
    count = word_count()
    if not count:
        try:
            count = load_dictionary()
        except Exception as exc:
            count = 0
            print(f"[ERROR] Gagal membaca kamus: {exc}")

    engine = "Rust" if _rust is not None else "Python"
    print(f"Login sebagai {bot.user} | {count:,} kata dimuat ({engine})")

    if not bot.commands_synced:
        for guild in bot.guilds:
            try:
                bot.tree.copy_global_to(guild=guild)
                synced = await bot.tree.sync(guild=guild)
                print(f"Slash command disinkronkan ke {guild.name}: {len(synced)} command")
            except discord.HTTPException as exc:
                print(f"[WARN] Gagal sync slash command di {guild.name}: {exc}")
        bot.commands_synced = True

    if bot.panel_sent:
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
            embed=make_panel_embed(bot.user, DEFAULT_STATE),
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
        return

    if not word_count():
        await message.reply(
            "Database kamus belum tersedia. Isi `data/kamus.json` sesuai petunjuk di README, lalu restart bot.",
            mention_author=False,
        )
        return

    mode_key, query = parsed
    shown, total = find_words_page(query, mode_key, state["sort"], page=0, page_size=PAGE_SIZE)
    embed = make_result_embed(state, mode_key, query, shown, total, page=0)
    view = ResultView(message.author.id, state, mode_key, query, total) if total > PAGE_SIZE else None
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
