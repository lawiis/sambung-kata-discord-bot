"""B&W Studio — pengeditan foto hitam-putih bergaya film untuk Sambung Kata bot.

Menangani image processing (Pillow), custom settings (modal Discord),
panel interaktif (view), preview live, apply, dan download.
"""

from __future__ import annotations

import asyncio
import io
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
            f"Grain **{settings['grain']}** · Sharpness **{settings['sharpness']}**\n"
            f"Tekan **Custom** untuk mengubah efek — preview langsung diperbarui tiap submit."
        ),
        color=discord.Color.dark_grey(),
        timestamp=discord.utils.utcnow(),
    )
    e.set_image(url="attachment://bw-preview.png")
    e.set_footer(text=f"{updated} · Panel khusus untuk uploader · timeout 10 menit")
    return e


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
        # ACK cepat dengan placeholder, lalu render + update preview live.
        try:
            await interaction.response.edit_message(
                content="⏳ Menyusun preview dari pengaturan baru...",
                embed=None,
                attachments=[],
                view=self.view_ref,
            )
        except discord.HTTPException:
            pass
        await self.view_ref.refresh(interaction, "Perubahan custom diterapkan")

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:
        traceback.print_exc()
        msg = f"⚠️ Modal gagal: `{type(error).__name__}: {error}`"[:500]
        try:
            if interaction.response.is_done():
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.response.send_message(msg, ephemeral=True)
        except discord.HTTPException:
            pass


class BwStudioView(discord.ui.View):
    def __init__(self, owner_id: int, source: bytes, source_name: str):
        super().__init__(timeout=600)
        self.owner_id = owner_id
        self.source = source
        self.source_name = source_name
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
        # Jangan biarkan interaksi mati diam-diam: cetak traceback ke terminal
        # dan beri tahu user lewat pesan ephemeral.
        traceback.print_exc()
        try:
            if not interaction.response.is_done():
                await interaction.response.defer(ephemeral=True, thinking=True)
            await interaction.followup.send(
                f"⚠️ B&W Studio error: `{type(error).__name__}: {error}`"[:500],
                ephemeral=True,
            )
        except discord.HTTPException:
            pass

    async def on_timeout(self) -> None:
        for child in self.children:
            child.disabled = True  # type: ignore[attr-defined]
        try:
            await self.message.edit(view=self)
        except discord.HTTPException:
            pass

    async def refresh(self, interaction: discord.Interaction, updated: str) -> None:
        """Render ulang dengan settings terkini lalu update preview di panel."""
        async with self._lock:
            if interaction.type is discord.InteractionType.component and not interaction.response.is_done():
                try:
                    await interaction.response.defer()
                except discord.HTTPException:
                    pass
            loop = asyncio.get_running_loop()
            t0 = loop.time()
            try:
                self.output = await render_bw_async(self.source, dict(self.custom))
            except BwError as exc:
                try:
                    await interaction.message.edit(
                        content=f"⚠️ {exc}", embed=None, attachments=[], view=None
                    )
                except discord.HTTPException:
                    pass
                return
            except Exception as exc:
                traceback.print_exc()
                try:
                    await interaction.message.edit(
                        content=f"⚠️ Gagal memproses gambar: `{type(exc).__name__}`",
                        embed=None,
                        attachments=[],
                        view=None,
                    )
                except discord.HTTPException:
                    pass
                return
            file = discord.File(io.BytesIO(self.output), filename="bw-preview.png")
            embed = _embed(self.custom, self.source_name, updated)
            print(
                f"[B&W] render {self.custom} selesai dalam {loop.time() - t0:.2f}s "
                f"({len(self.output) / 1024:.0f} KB) untuk {self.source_name}"
            )
            try:
                # Message.edit() tidak menerima file= — attachment lewat attachments=.
                await interaction.message.edit(content=None, embed=embed, attachments=[file])
            except discord.NotFound:
                self.stop()
            except Exception:
                # Jangan telan error diam-diam: cetak traceback dan kirim
                # preview lewat followup supaya user tetap dapat hasilnya.
                traceback.print_exc()
                try:
                    await interaction.followup.send(
                        content="Preview terbaru:",
                        embed=embed,
                        file=discord.File(io.BytesIO(self.output), filename="bw-preview.png"),
                        ephemeral=True,
                    )
                except discord.HTTPException:
                    pass

    @discord.ui.button(label="Custom", emoji="🎛️", style=discord.ButtonStyle.secondary, custom_id="bw:custom")
    async def custom_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(BwCustomModal(self))

    @discord.ui.button(label="Apply", emoji="✅", style=discord.ButtonStyle.success, custom_id="bw:apply")
    async def apply_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        await self.refresh(interaction, f"Diterapkan ke channel")
        if self.output is None:
            return
        await interaction.followup.send(
            f"Hasil B&W Studio dari **{interaction.user.display_name}**:",
            file=discord.File(io.BytesIO(self.output), filename="bw-edited.png"),
            ephemeral=False,
        )

    @discord.ui.button(label="Download", emoji="⬇️", style=discord.ButtonStyle.primary, custom_id="bw:download")
    async def download_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        await self.refresh(interaction, "Diunduh")
        if self.output is None:
            return
        await interaction.followup.send(
            "Hasil edit B&W Studio:",
            file=discord.File(io.BytesIO(self.output), filename="bw-edited.png"),
            ephemeral=False,
        )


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
    view = BwStudioView(interaction.user.id, data, att.filename or "foto")
    view.output = preview
    embed = _embed(view.custom, view.source_name, "Preview awal")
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
    view = BwStudioView(message.author.id, data, att.filename or "foto")
    view.output = preview
    embed = _embed(view.custom, view.source_name, "Preview awal")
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
