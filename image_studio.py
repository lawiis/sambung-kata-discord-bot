"""B&W Studio — pengeditan foto hitam-putih bergaya film untuk Sambung Kata bot.

Menangani image processing (Pillow), custom settings (modal Discord),
panel interaktif (view), preview live sebagai pesan baru + konfirmasi,
apply, dan efek acak.
"""

from __future__ import annotations

import asyncio
import io
import random
import traceback
from typing import Any, Optional

import discord
from PIL import Image, ImageChops, ImageEnhance, ImageOps

MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 20_000_000
SUPPORTED_FORMATS = {"JPEG", "PNG", "WEBP", "GIF", "BMP", "TIFF", "HEIF", "HEIC", "APNG"}

CUSTOM_LIMITS = {
    "contrast": (0, 300),
    "grain": (0, 100),
    "brightness": (0, 200),
    "sharpness": (0, 300),
}

DEFAULT_CUSTOM = {"brightness": 105, "contrast": 125, "grain": 35, "sharpness": 120}


def random_params() -> dict[str, int]:
    """Kombinasi efek acak yang tetap dalam rentang enak dipandang."""
    return {
        "brightness": random.randint(85, 125),
        "contrast": random.randint(90, 220),
        "grain": random.randint(10, 90),
        "sharpness": random.randint(60, 200),
    }


class BwError(Exception):
    """Error yang aman ditampilkan ke user."""


# ---------------------------------------------------------------- image processing


def validate_custom(values: dict[str, str]) -> tuple[Optional[dict[str, int]], list[str]]:
    """Validasi input numerik string dari modal. Return (params|None, errors)."""
    errors: list[str] = []
    out: dict[str, int] = {}
    for key, (lo, hi) in CUSTOM_LIMITS.items():
        raw = (values.get(key) or "").strip()
        try:
            num = int(raw)
        except ValueError:
            errors.append(f"`{key}` harus angka bulat (dapat: `{raw or 'kosong'}`)")
            continue
        if not lo <= num <= hi:
            errors.append(f"`{key}` harus {lo}-{hi} (dapat: {num})")
            continue
        out[key] = num
    if errors:
        return None, errors
    return out, []


def render_bw(data: bytes, params: dict[str, Any]) -> bytes:
    """Pipeline penuh (blokir — jalankan lewat asyncio.to_thread)."""
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception as exc:
        raise BwError(f"Gambar tidak bisa dibaca atau formatnya rusak: {type(exc).__name__}") from exc

    if (im.format or "").upper() not in SUPPORTED_FORMATS:
        raise BwError(f"Format `{im.format or 'tidak dikenal'}` tidak didukung.")
    if im.width * im.height > MAX_PIXELS:
        raise BwError(
            f"Resolusi terlalu besar: {im.width * im.height / 1_000_000:.1f} MP "
            f"(maks {MAX_PIXELS // 1_000_000} MP)."
        )

    im = ImageOps.exif_transpose(im)
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        rgba = im.convert("RGBA")
        base = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        base.alpha_composite(rgba)
        im = base.convert("RGB")
    else:
        im = im.convert("RGB")

    g = im.convert("L")
    g = ImageEnhance.Brightness(g).enhance(params["brightness"] / 100)
    g = ImageEnhance.Contrast(g).enhance(params["contrast"] / 100)

    grain = int(params.get("grain", 0))
    if grain > 0:
        sigma = max(2, int(round(grain * 1.1)))
        noise = Image.effect_noise(g.size, sigma)
        # (im + noise) / 2 lalu re-expand → im + (noise - 128), clamp 0-255.
        mixed = ImageChops.add(g, noise, scale=2.0, offset=0)
        g = mixed.point(lambda v: min(255, max(0, v * 2 - 128)))

    g = ImageEnhance.Sharpness(g).enhance(params["sharpness"] / 100)

    buf = io.BytesIO()
    # Tanpa optimize=True: encode PNG optimize bisa puluhan detik untuk foto
    # beresolusi besar dan membuat preview terlihat "stuck loading".
    g.save(buf, "PNG")
    out = buf.getvalue()
    # PNG foto ber-noise buruk kompresinya; jaga hasil tetap di bawah batas
    # upload Discord (8 MB) dengan downscale bertahap bila perlu.
    scale = 1.0
    while len(out) > 7_500_000 and scale > 0.3:
        scale *= 0.75
        smaller = g.copy()
        smaller.thumbnail((max(1, int(g.width * scale)), max(1, int(g.height * scale))))
        buf = io.BytesIO()
        smaller.save(buf, "PNG")
        out = buf.getvalue()
    return out


async def render_bw_async(data: bytes, params: dict[str, Any]) -> bytes:
    return await asyncio.to_thread(render_bw, data, params)


def pick_image_attachment(message: discord.Message) -> Optional[discord.Attachment]:
    for att in message.attachments:
        ct = (att.content_type or "").lower()
        if ct.startswith("image/") and "svg" not in ct:
            return att
    return None


async def read_attachment_bytes(att: discord.Attachment) -> bytes:
    if att.size and att.size > MAX_FILE_BYTES:
        raise BwError(f"File terlalu besar: {att.size / 1048576:.1f} MB (maks 8 MB).")
    try:
        data = await att.read()
    except discord.HTTPException as exc:
        raise BwError(f"Gagal mengunduh attachment: `{exc}`") from exc
    if len(data) > MAX_FILE_BYTES:
        raise BwError(f"File terlalu besar: {len(data) / 1048576:.1f} MB (maks 8 MB).")
    if not data:
        raise BwError("File kosong.")
    return data


# ---------------------------------------------------------------- Discord UI


def _embed(settings: dict[str, int], source_name: str, updated: str) -> discord.Embed:
    e = discord.Embed(
        title="B&W Studio",
        description=(
            f"Sumber: `{source_name[:50] or 'foto'}`\n"
            f"Brightness **{settings['brightness']}** · Contrast **{settings['contrast']}** · "
            f"Grain **{settings['grain']}** · Sharpness **{settings['sharpness']}**"
        ),
        color=discord.Color.dark_grey(),
        timestamp=discord.utils.utcnow(),
    )
    e.set_image(url="attachment://bw-preview.png")
    e.set_footer(text=updated)
    return e


def _confirm_text() -> str:
    return "✨ Hasil render terbarumu sudah jadi. Gimana, puas dengan hasilnya?"


async def _send_error(interaction: discord.Interaction, text: str) -> None:
    try:
        if interaction.response.is_done():
            await interaction.followup.send(text, ephemeral=True)
        else:
            await interaction.response.send_message(text, ephemeral=True)
    except discord.HTTPException:
        pass


class BwResultView(discord.ui.View):
    """Pesan konfirmasi untuk satu hasil render: Apply / Acak / Customize lagi."""

    def __init__(self, studio: "BwStudioView"):
        super().__init__(timeout=600)
        self.studio = studio

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.studio.owner_id:
            await interaction.response.send_message(
                "Konfirmasi ini hanya untuk user yang mengunggah fotonya.", ephemeral=True
            )
            return False
        return True

    async def on_error(self, interaction: discord.Interaction, error: Exception, item) -> None:
        traceback.print_exc()
        await _send_error(interaction, f"⚠️ B&W Studio error: `{type(error).__name__}: {error}`"[:500])

    async def on_timeout(self) -> None:
        for child in self.children:
            child.disabled = True  # type: ignore[attr-defined]
        try:
            await self.message.edit(view=self)
        except discord.HTTPException:
            pass

    @discord.ui.button(label="Apply", emoji="✅", style=discord.ButtonStyle.success, custom_id="bwres:apply")
    async def apply_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.studio.send_final(interaction)

    @discord.ui.button(label="Acak", emoji="🎲", style=discord.ButtonStyle.primary, custom_id="bwres:random")
    async def random_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.studio.randomize(interaction)

    @discord.ui.button(label="Customize lagi", emoji="🎛️", style=discord.ButtonStyle.secondary, custom_id="bwres:custom")
    async def custom_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(BwCustomModal(self.studio))


class BwCustomModal(discord.ui.Modal, title="Custom B&W Effect"):
    contrast = discord.ui.TextInput(
        label="Contrast (0-300)", placeholder="contoh: 140", max_length=4, required=True
    )
    grain = discord.ui.TextInput(
        label="Grain (0-100)", placeholder="contoh: 40", max_length=4, required=True
    )
    brightness = discord.ui.TextInput(
        label="Brightness (0-200)", placeholder="contoh: 100", max_length=4, required=True
    )
    sharpness = discord.ui.TextInput(
        label="Sharpness (0-300)", placeholder="contoh: 120", max_length=4, required=True
    )

    def __init__(self, view: "BwStudioView"):
        super().__init__()
        self.view_ref = view
        c = view.custom
        self.contrast.default = str(c["contrast"])
        self.grain.default = str(c["grain"])
        self.brightness.default = str(c["brightness"])
        self.sharpness.default = str(c["sharpness"])

    async def on_submit(self, interaction: discord.Interaction) -> None:
        params, errors = validate_custom(
            {
                "contrast": str(self.contrast.value or ""),
                "grain": str(self.grain.value or ""),
                "brightness": str(self.brightness.value or ""),
                "sharpness": str(self.sharpness.value or ""),
            }
        )
        if errors:
            await interaction.response.send_message(
                "Nilai custom tidak valid:\n" + "\n".join(f"- {x}" for x in errors),
                ephemeral=True,
            )
            return
        self.view_ref.custom = params
        # ACK cepat dengan placeholder, lalu render dan kirim hasil sebagai
        # pesan baru (bukan edit pesan panel). Pesan status dihapus begitu
        # hasil render terkirim.
        status_msg = None
        try:
            status_msg = await interaction.response.edit_message(
                content="⏳ Merender efek baru...", embed=None, attachments=[], view=self.view_ref
            )
        except discord.HTTPException:
            pass
        await self.view_ref.render_and_deliver(interaction, replace=status_msg)

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:
        traceback.print_exc()
        await _send_error(interaction, f"⚠️ Modal gagal: `{type(error).__name__}: {error}`"[:500])


class BwStudioView(discord.ui.View):
    def __init__(self, owner_id: int, source: bytes, source_name: str, *, ephemeral: bool = True):
        super().__init__(timeout=600)
        self.owner_id = owner_id
        self.source = source
        self.source_name = source_name
        self.ephemeral = ephemeral
        self.custom = dict(DEFAULT_CUSTOM)
        self.output: Optional[bytes] = None
        self._lock = asyncio.Lock()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(
                "Panel B&W Studio ini hanya bisa dipakai oleh user yang mengunggah fotonya.",
                ephemeral=True,
            )
            return False
        return True

    async def on_error(self, interaction: discord.Interaction, error: Exception, item) -> None:
        traceback.print_exc()
        await _send_error(interaction, f"⚠️ B&W Studio error: `{type(error).__name__}: {error}`"[:500])

    async def on_timeout(self) -> None:
        for child in self.children:
            child.disabled = True  # type: ignore[attr-defined]
        try:
            await self.message.edit(view=self)
        except discord.HTTPException:
            pass

    async def render_and_deliver(
        self, interaction: discord.Interaction, *, replace: Optional[discord.InteractionMessage] = None
    ) -> None:
        """Render settings terkini lalu kirim hasilnya sebagai pesan baru + konfirmasi."""
        async with self._lock:
            loop = asyncio.get_running_loop()
            t0 = loop.time()
            try:
                self.output = await render_bw_async(self.source, dict(self.custom))
            except Exception as exc:
                traceback.print_exc()
                await _send_error(
                    interaction,
                    f"⚠️ Gagal memproses gambar: `{type(exc).__name__}: {exc}`"[:500],
                )
                return
            print(
                f"[B&W] render {self.custom} selesai dalam {loop.time() - t0:.2f}s "
                f"({len(self.output) / 1024:.0f} KB) untuk {self.source_name}"
            )
        embed = _embed(self.custom, self.source_name, "Hasil render terbaru")
        try:
            await interaction.followup.send(
                content=_confirm_text(),
                embed=embed,
                file=discord.File(io.BytesIO(self.output), filename="bw-preview.png"),
                view=BwResultView(self),
                ephemeral=self.ephemeral,
            )
        except discord.HTTPException:
            traceback.print_exc()
            return
        # Hasil sudah terkirim — bersihkan pesan status "Merender..." bila ada.
        if replace is not None:
            try:
                await replace.delete()
            except discord.HTTPException:
                pass

    async def randomize(self, interaction: discord.Interaction) -> None:
        """Generate efek acak lalu render sebagai pesan baru + konfirmasi."""
        self.custom = random_params()
        try:
            status_msg = await interaction.response.edit_message(
                content="⏳ Merender efek acak...", embed=None, attachments=[], view=self
            )
        except discord.HTTPException:
            status_msg = None
        await self.render_and_deliver(interaction, replace=status_msg)

    async def send_final(self, interaction: discord.Interaction, *, label: Optional[str] = None) -> None:
        """Kirim hasil akhir (bw-edited.png) ke channel sebagai pesan publik."""
        await interaction.response.defer()
        if self.output is None:
            async with self._lock:
                try:
                    self.output = await render_bw_async(self.source, dict(self.custom))
                except Exception as exc:
                    traceback.print_exc()
                    await _send_error(interaction, f"⚠️ Gagal memproses gambar: `{exc}`"[:500])
                    return
        text = label or f"Hasil B&W Studio dari **{interaction.user.display_name}**:"
        await interaction.followup.send(
            text,
            file=discord.File(io.BytesIO(self.output), filename="bw-edited.png"),
            ephemeral=False,
        )

    @discord.ui.button(label="Custom", emoji="🎛️", style=discord.ButtonStyle.secondary, custom_id="bw:custom")
    async def custom_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(BwCustomModal(self))

    @discord.ui.button(label="Apply", emoji="✅", style=discord.ButtonStyle.success, custom_id="bw:apply")
    async def apply_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.send_final(interaction)

    @discord.ui.button(label="Acak", emoji="🎲", style=discord.ButtonStyle.primary, custom_id="bw:random")
    async def random_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.randomize(interaction)


# ---------------------------------------------------------------- entry points


async def open_from_attachment(
    interaction: discord.Interaction, att: discord.Attachment, *, ephemeral: bool = True
) -> None:
    """Path /bw slash command: defer lalu kirim panel ephemeral."""
    await interaction.response.defer(ephemeral=ephemeral, thinking=True)
    try:
        data = await read_attachment_bytes(att)
        preview = await render_bw_async(data, dict(DEFAULT_CUSTOM))
    except BwError as exc:
        await interaction.followup.send(f"⚠️ {exc}", ephemeral=True)
        return
    except Exception as exc:
        await interaction.followup.send(
            f"⚠️ Gagal memproses gambar: `{type(exc).__name__}`", ephemeral=True
        )
        return
    view = BwStudioView(interaction.user.id, data, att.filename or "foto", ephemeral=ephemeral)
    view.output = preview
    embed = _embed(view.custom, view.source_name, "Preview awal · tekan Custom untuk atur efek")
    await interaction.followup.send(
        embed=embed, file=discord.File(io.BytesIO(preview), filename="bw-preview.png"),
        view=view, ephemeral=ephemeral,
    )


async def auto_open(message: discord.Message) -> bool:
    """Path deteksi otomatis: balas dengan panel B&W Studio bila ada attachment gambar."""
    att = pick_image_attachment(message)
    if att is None:
        return False
    try:
        data = await read_attachment_bytes(att)
        preview = await render_bw_async(data, dict(DEFAULT_CUSTOM))
    except BwError as exc:
        try:
            await message.reply(f"📷 B&W Studio: {exc}", mention_author=False)
        except discord.HTTPException:
            pass
        return True
    except Exception:
        return False
    view = BwStudioView(message.author.id, data, att.filename or "foto", ephemeral=False)
    view.output = preview
    embed = _embed(view.custom, view.source_name, "Preview awal · tekan Custom untuk atur efek")
    try:
        await message.reply(
            "📷 **B&W Studio** — foto terdeteksi, ini preview hitam-putih:",
            embed=embed,
            file=discord.File(io.BytesIO(preview), filename="bw-preview.png"),
            view=view,
            mention_author=False,
            allowed_mentions=discord.AllowedMentions.none(),
        )
    except discord.HTTPException:
        return False
    return True
