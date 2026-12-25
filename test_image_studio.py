"""Tes B&W Studio: processing, custom settings, validasi, gambar rusak, batas ukuran/resolusi, alur UI."""

import asyncio
import inspect
import io
import statistics
import sys

import discord
from PIL import Image

import image_studio as st


def make_photo(w=120, h=90, seed=3):
    import random

    rng = random.Random(seed)
    px = bytearray(w * h * 3)
    for i in range(len(px)):
        px[i] = rng.randint(0, 255)
    return Image.frombytes("RGB", (w, h), bytes(px))


def png_bytes(im):
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


COMBOS = [
    {"brightness": 105, "contrast": 125, "grain": 35, "sharpness": 120},
    {"brightness": 88, "contrast": 215, "grain": 22, "sharpness": 170},
    {"brightness": 100, "contrast": 140, "grain": 90, "sharpness": 95},
    {"brightness": 115, "contrast": 92, "grain": 48, "sharpness": 55},
    {"brightness": 120, "contrast": 75, "grain": 10, "sharpness": 45},
    {"brightness": 92, "contrast": 265, "grain": 15, "sharpness": 230},
    {"brightness": 0, "contrast": 0, "grain": 0, "sharpness": 0},
    {"brightness": 200, "contrast": 300, "grain": 100, "sharpness": 300},
]


def test_render_combinations():
    data = png_bytes(make_photo())
    sigs = []
    for params in COMBOS:
        out = st.render_bw(data, params)
        assert out[:8] == b"\x89PNG\r\n\x1a\n", "bukan PNG"
        im = Image.open(io.BytesIO(out))
        assert im.mode == "L", f"bukan grayscale ({im.mode})"
        sigs.append((len(out), round(statistics.mean(im.tobytes()), 2)))
    means = [s[1] for s in sigs[:6]]
    assert len(set(means)) >= 5, f"karakter visual terlalu mirip: {means}"
    print("PASS render: kombinasi custom berbeda -> output PNG grayscale berbeda:", means)


def test_custom_validation():
    ok, errs = st.validate_custom({"contrast": "150", "grain": "50", "brightness": "120", "sharpness": "200"})
    assert ok and not errs, (ok, errs)
    ok, errs = st.validate_custom({"contrast": "301", "grain": "-1", "brightness": "abc", "sharpness": ""})
    assert ok is None and len(errs) == 4, (ok, errs)
    ok, errs = st.validate_custom({"contrast": "0", "grain": "0", "brightness": "0", "sharpness": "0"})
    assert ok and not errs
    ok, errs = st.validate_custom({"contrast": "300", "grain": "100", "brightness": "200", "sharpness": "300"})
    assert ok and not errs
    print("PASS validasi custom: batas & input non-numerik ditolak")


def test_corrupt():
    try:
        st.render_bw(b"ini bukan gambar sama sekali", st.DEFAULT_CUSTOM)
        raise AssertionError("corrupt image tidak dilempar BwError")
    except st.BwError as exc:
        print("PASS gambar rusak:", exc)
    try:
        st.render_bw(b"", st.DEFAULT_CUSTOM)
        raise AssertionError("file kosong tidak dilempar BwError")
    except st.BwError:
        print("PASS file kosong ditolak")


def test_oversize():
    class FakeAtt:
        def __init__(self, size, payload):
            self.size = size
            self._p = payload
            self.filename = "x.png"

        async def read(self):
            return self._p

    big = FakeAtt(st.MAX_FILE_BYTES + 1, b"")
    try:
        asyncio.run(st.read_attachment_bytes(big))
        raise AssertionError("attachment > 8MB lolos")
    except st.BwError as exc:
        print("PASS attachment >8MB ditolak (header):", exc)
    lying = FakeAtt(10, b"x" * (st.MAX_FILE_BYTES + 1))
    try:
        asyncio.run(st.read_attachment_bytes(lying))
        raise AssertionError("payload > 8MB lolos")
    except st.BwError as exc:
        print("PASS payload >8MB ditolak (setelah read):", exc)


def test_overres():
    im = Image.new("L", (5000, 4200), 128)  # 21 MP
    try:
        st.render_bw(png_bytes(im), st.DEFAULT_CUSTOM)
        raise AssertionError("resolusi >20MP lolos")
    except st.BwError as exc:
        print("PASS >20MP ditolak:", exc)


def test_exif_and_alpha():
    im = Image.new("RGB", (10, 40))
    ex = Image.Exif()
    ex[274] = 6  # rotate 90 CW
    buf = io.BytesIO()
    im.save(buf, "JPEG", exif=ex.tobytes())
    out = st.render_bw(buf.getvalue(), {**st.DEFAULT_CUSTOM, "grain": 0})
    o = Image.open(io.BytesIO(out))
    assert o.size == (40, 10), f"EXIF tidak diterapkan: {o.size}"
    rgba = Image.new("RGBA", (30, 30), (255, 0, 0, 128))
    out2 = Image.open(io.BytesIO(st.render_bw(png_bytes(rgba), st.DEFAULT_CUSTOM)))
    assert out2.size == (30, 30) and out2.mode == "L"
    print("PASS EXIF orientation + alpha flattening")


def test_view_wiring():
    class Ch:
        id = 1

    class Msg:
        def __init__(self):
            self.replies = []

        async def reply(self, *a, **k):
            self.replies.append(k)

    class Att:
        size = 1000
        filename = "foto.png"
        content_type = "image/png"

        async def read(self):
            return png_bytes(make_photo(60, 60))

    class Author:
        id = 42
        display_name = "tester"

    msg = Msg()
    msg.attachments = [Att()]
    msg.author = Author()
    msg.channel = Ch()

    handled = asyncio.run(st.auto_open(msg))
    assert handled and len(msg.replies) == 1, "auto_open tidak mengirim panel"
    k = msg.replies[0]
    view = k["view"]
    assert isinstance(view, st.BwStudioView) and view.owner_id == 42
    assert view.output[:8] == b"\x89PNG\r\n\x1a\n"
    labels = sorted(getattr(c, "label", "?") for c in view.children)
    assert labels == ["Acak", "Apply", "Custom"], labels
    assert not any(isinstance(c, discord.ui.Select) for c in view.children), "dropdown preset harus hilang"

    msg2 = Msg()
    msg2.attachments = []
    msg2.author = Author()
    msg2.channel = Ch()
    assert asyncio.run(st.auto_open(msg2)) is False

    msg_edit_params = set(inspect.signature(discord.Message.edit).parameters)
    resp_edit_params = set(inspect.signature(discord.InteractionResponse.edit_message).parameters)
    followup_params = set(inspect.signature(discord.Webhook.send).parameters)

    class FakeStatusMsg:
        def __init__(self):
            self.deleted = False

        async def delete(self):
            self.deleted = True

    class FakeResp:
        def __init__(self):
            self.deferred = None
            self.status = FakeStatusMsg()

        def is_done(self):
            return False

        async def defer(self, **kwargs):
            self.deferred = kwargs

        async def edit_message(self, **kwargs):
            self.edited_msg = kwargs
            return self.status

        async def send_message(self, *a, **kwargs):
            self.sent_msg = kwargs

        async def send_modal(self, modal):
            self.sent_modal = modal

    class FakeMsg2:
        def __init__(self):
            self.edits = []
            self.deleted = False

        async def edit(self, **kwargs):
            self.edits.append(kwargs)

        async def delete(self):
            self.deleted = True

    class FakeFollowup:
        def __init__(self):
            self.sent = []

        async def send(self, *a, **k):
            self.sent.append(k)

    class FakeInt:
        def __init__(self, itype):
            self.type = itype
            self.data = {"custom_id": "bw:custom"}
            self.response = FakeResp()
            self.message = FakeMsg2()
            self.followup = FakeFollowup()
            self.user = Author()

    # Alur utama: submit modal custom → render → foto dikirim sebagai PESAN BARU
    # dengan tombol konfirmasi (bukan edit pesan panel).
    modal = st.BwCustomModal(view)
    modal.contrast._value = "250"
    modal.grain._value = "70"
    modal.brightness._value = "90"
    modal.sharpness._value = "180"
    before = view.output
    mit = FakeInt(discord.InteractionType.modal_submit)
    asyncio.run(modal.on_submit(mit))
    assert view.custom == {"contrast": 250, "grain": 70, "brightness": 90, "sharpness": 180}
    assert view.output != before, "output tidak berubah setelah submit modal"
    assert getattr(mit.response, "edited_msg", None), "modal tidak ACK placeholder"
    assert not set(mit.response.edited_msg) - resp_edit_params
    assert not mit.message.edits, "panel tidak boleh di-edit; hasil harus jadi pesan baru"
    assert len(mit.followup.sent) == 1, "hasil render tidak dikirim sebagai pesan baru"
    assert mit.message.deleted, "pesan status 'Merender...' tidak dihapus setelah hasil terkirim"
    sent = mit.followup.sent[0]
    assert not set(sent) - followup_params, set(sent) - followup_params
    assert sent["file"].filename == "bw-preview.png"
    assert isinstance(sent["view"], st.BwResultView), "pesan baru harus punya view konfirmasi"
    assert "hasil" in sent["content"].lower()
    assert "apply" not in sent["content"].lower(), "teks konfirmasi tidak perlu menjelaskan tombol"
    res_labels = sorted(getattr(c, "label", "?") for c in sent["view"].children)
    assert res_labels == ["Acak", "Apply", "Customize lagi"], res_labels
    assert sent["ephemeral"] is False, "panel auto-detect harus publik"

    # Submit modal dengan nilai invalid → pesan error, settings tidak berubah.
    modal2 = st.BwCustomModal(view)
    modal2.contrast._value = "999"
    modal2.grain._value = "x"
    modal2.brightness._value = "90"
    modal2.sharpness._value = "180"
    mit2 = FakeInt(discord.InteractionType.modal_submit)
    asyncio.run(modal2.on_submit(mit2))
    assert view.custom["contrast"] == 250, "settings berubah padahal input invalid"

    # Tombol konfirmasi pada pesan hasil: Apply / Download / Customize lagi.
    rview = mit.followup.sent[0]["view"]
    rbtn_apply = next(c for c in rview.children if getattr(c, "custom_id", None) == "bwres:apply")
    rbtn_custom = next(c for c in rview.children if getattr(c, "custom_id", None) == "bwres:custom")
    rit = FakeInt(discord.InteractionType.component)
    asyncio.run(rbtn_apply.callback(rit))
    assert rit.response.deferred == {}
    assert not rit.message.edits, "konfirmasi Apply tidak boleh mengedit pesan"
    assert rit.followup.sent and rit.followup.sent[0]["ephemeral"] is False
    assert rit.followup.sent[0]["file"].filename == "bw-edited.png"
    rit2 = FakeInt(discord.InteractionType.component)
    asyncio.run(rbtn_custom.callback(rit2))
    assert isinstance(getattr(rit2.response, "sent_modal", None), st.BwCustomModal), \
        "Customize lagi harus membuka modal"

    # Apply & Acak pada panel utama.
    btn_apply = next(c for c in view.children if getattr(c, "custom_id", None) == "bw:apply")
    btn_rand = next(c for c in view.children if getattr(c, "custom_id", None) == "bw:random")
    it2 = FakeInt(discord.InteractionType.component)
    asyncio.run(btn_apply.callback(it2))
    assert it2.response.deferred == {}
    assert not it2.message.edits, "Apply tidak boleh mengedit pesan panel"
    assert it2.followup.sent and it2.followup.sent[0]["ephemeral"] is False
    assert it2.followup.sent[0]["file"].filename == "bw-edited.png"

    # Acak: ganti settings random → render → pesan baru, status lama dihapus.
    before_rand = dict(view.custom)
    it3 = FakeInt(discord.InteractionType.component)
    asyncio.run(btn_rand.callback(it3))
    assert not set(it3.response.edited_msg) - resp_edit_params
    assert view.custom != before_rand, "Acak tidak mengubah settings"
    assert all(k in view.custom for k in ("brightness", "contrast", "grain", "sharpness"))
    assert it3.followup.sent, "Acak tidak mengirim pesan baru"
    assert it3.followup.sent[-1]["file"].filename == "bw-preview.png"
    assert isinstance(it3.followup.sent[-1]["view"], st.BwResultView)
    assert it3.message.deleted, "status Acak tidak dihapus setelah hasil terkirim"
    print("PASS UI: modal -> pesan baru + konfirmasi (Apply/Acak/Customize lagi), status dihapus, apply publik")


def test_resolution_preserved():
    """Foto di bawah batas upload harus mempertahankan resolusi asli (tidak di-downscale/burem)."""
    for size in [(640, 480), (1920, 1080), (2048, 1536)]:
        im = make_photo(size[0], size[1], seed=size[0] % 97)
        out = st.render_bw(png_bytes(im), {**st.DEFAULT_CUSTOM, "grain": 40})
        o = Image.open(io.BytesIO(out))
        assert o.size == size, f"resolusi berubah {size} -> {o.size}"
        assert o.mode == "L"
    print("PASS resolusi: output == input untuk 640x480, 1920x1080, 2048x1536 (lossless, tanpa downscale)")


def test_output_size_cap():
    rng = __import__("random").Random(7)
    im = Image.frombytes("RGB", (4000, 3000), bytes(rng.randrange(256) for _ in range(4000 * 3000 * 3)))
    out = st.render_bw(png_bytes(im), {**st.DEFAULT_CUSTOM, "grain": 100})
    assert len(out) <= 8 * 1024 * 1024, f"hasil {len(out) / 1048576:.1f} MB melebihi batas upload Discord"
    assert out[:8] == b"\x89PNG\r\n\x1a\n"
    print("PASS output cap: PNG 12MP ber-noise dipangkas <= 8MB:", round(len(out) / 1048576, 2), "MB")


def test_config_overrides():
    """Setting dari dashboard (config.bw_studio) harus menyetir batas, default, dan rentang acak."""
    original = st._settings
    st._settings = lambda: {
        "enabled": False,
        "auto_detect": False,
        "max_mb": 3,
        "max_megapixels": 5,
        "default_params": {"brightness": 90, "contrast": 200, "grain": 60, "sharpness": 80},
        "random_ranges": {
            "brightness": [100, 100],
            "contrast": [150, 150],
            "grain": [5, 5],
            "sharpness": [70, 70],
        },
    }
    try:
        assert st.is_enabled() is False
        assert st.auto_detect_enabled() is False
        assert st.cfg_max_file_bytes() == 3 * 1024 * 1024
        assert st.cfg_max_pixels() == 5_000_000
        assert st.cfg_default_params() == {"brightness": 90, "contrast": 200, "grain": 60, "sharpness": 80}
        rp = st.random_params()
        assert rp == {"brightness": 100, "contrast": 150, "grain": 5, "sharpness": 70}, rp

        # Batas resolusi custom (5MP): foto 6MP harus ditolak.
        im6mp = Image.new("L", (3000, 2000), 128)
        try:
            st.render_bw(png_bytes(im6mp), st.DEFAULT_CUSTOM)
            raise AssertionError("max_megapixels custom tidak diterapkan")
        except st.BwError:
            pass

        # Rentang acak invalid (min > max) -> fallback ke rentang default yang aman.
        st._settings = lambda: {"random_ranges": {"grain": [50, 10]}}
        lo, hi = st.DEFAULT_RANDOM_RANGES["grain"]
        assert lo <= st.random_params()["grain"] <= hi, "rentang invalid tidak fallback ke default"

        # Nilai default_params di luar batas -> dijepit (clamp), tidak crash.
        st._settings = lambda: {"default_params": {"brightness": 9999, "grain": -5}}
        clamped = st.cfg_default_params()
        assert clamped["brightness"] == 200 and clamped["grain"] == 0, clamped
    finally:
        st._settings = original
    print("PASS config: setting dashboard menyetir batas, default, rentang acak + clamp/fallback")


def test_config_validation():
    """Validator config.py menolak nilai B&W Studio yang tidak valid & menerima yang valid."""
    import config

    good = {
        "enabled": True,
        "auto_detect": False,
        "max_mb": 12,
        "max_megapixels": 30,
        "default_params": {"brightness": 100, "contrast": 140, "grain": 20, "sharpness": 110},
        "random_ranges": {
            "brightness": [80, 120],
            "contrast": [100, 200],
            "grain": [10, 50],
            "sharpness": [60, 150],
        },
    }
    cleaned, errors = config.validate({"bw_studio": good})
    assert not errors, errors
    assert cleaned["bw_studio"]["max_mb"] == 12
    assert cleaned["bw_studio"]["random_ranges"]["grain"] == [10, 50]

    bad = {
        "max_mb": 99,
        "max_megapixels": "x",
        "default_params": {"grain": 500, "unknown": 1},
        "random_ranges": {"contrast": [200, 100], "brightness": [1, 2, 3]},
    }
    _, errors = config.validate({"bw_studio": bad})
    assert len(errors) >= 5, f"validator terlalu longgar: {errors}"
    print(f"PASS config validation: {len(errors)} nilai invalid ditolak")


if __name__ == "__main__":
    # Paksa setting default agar semua tes deterministik (tidak tergantung isi data/settings.json).
    st._settings = lambda: {}
    fns = [
        test_render_combinations, test_custom_validation, test_corrupt, test_oversize,
        test_overres, test_exif_and_alpha, test_resolution_preserved, test_output_size_cap,
        test_view_wiring, test_config_overrides, test_config_validation,
    ]
    failed = 0
    for fn in fns:
        try:
            fn()
        except Exception as exc:
            failed += 1
            print(f"FAIL {fn.__name__}: {type(exc).__name__}: {exc}")
    sys.exit(1 if failed else 0)
