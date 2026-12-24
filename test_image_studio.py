"""Tes B&W Studio: processing, preset, validasi, gambar rusak, batas ukuran/resolusi."""

import asyncio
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


def test_presets():
    data = png_bytes(make_photo())
    outs = {}
    for name in st.PRESET_ORDER:
        params = st.params_for(name, st.DEFAULT_CUSTOM) if name != "Custom" else {**st.DEFAULT_CUSTOM, "fade": 0.0}
        out = st.render_bw(data, params)
        assert out[:8] == b"\x89PNG\r\n\x1a\n", f"{name}: bukan PNG"
        im = Image.open(io.BytesIO(out))
        assert im.mode == "L", f"{name}: bukan grayscale ({im.mode})"
        outs[name] = out
    # Setiap preset menghasilkan byte yang berbeda (karakter visual berbeda)
    sigs = {k: (len(v), statistics.mean(Image.open(io.BytesIO(v)).getdata())) for k, v in outs.items()}
    lens = [v[0] for v in sigs.values()]
    assert len(set(lens)) >= len(lens) - 1, f"output preset terlalu identik: {sigs}"
    means = [round(v[1], 2) for v in sigs.values()]
    assert len(set(means)) >= 5, f"rata-rata luminance terlalu mirip: {means}"
    print("PASS presets: 7 preset unik, semua PNG grayscale, mean:", means)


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
        st.render_bw(b"ini bukan gambar sama sekali", st.PRESETS["Noir"])
        raise AssertionError("corrupt image tidak dilempar BwError")
    except st.BwError as exc:
        print("PASS gambar rusak:", exc)
    try:
        st.render_bw(b"", st.PRESETS["Noir"])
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
        st.render_bw(png_bytes(im), st.PRESETS["Noir"])
        raise AssertionError("resolusi >20MP lolos")
    except st.BwError as exc:
        print("PASS >20MP ditolak:", exc)


def test_exif_and_alpha():
    im = Image.new("RGB", (10, 40))
    ex = Image.Exif()
    ex[274] = 6  # rotate 90 CW
    buf = io.BytesIO()
    im.save(buf, "JPEG", exif=ex.tobytes())
    out = st.render_bw(buf.getvalue(), {**st.PRESETS["Classic Film"], "grain": 0})
    o = Image.open(io.BytesIO(out))
    assert o.size == (40, 10), f"EXIF tidak diterapkan: {o.size}"
    rgba = Image.new("RGBA", (30, 30), (255, 0, 0, 128))
    out2 = Image.open(io.BytesIO(st.render_bw(png_bytes(rgba), st.PRESETS["Vintage"])))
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
    labels = sorted(
        getattr(c, "label", None) or getattr(c, "placeholder", None) or "?"
        for c in view.children
    )
    assert len(view.children) == 4, view.children
    assert len(view.preset_select.options) == 7
    # teks pesan lain tanpa gambar tidak memicu studio
    msg2 = Msg()
    msg2.attachments = []
    msg2.author = Author()
    msg2.channel = Ch()
    assert asyncio.run(st.auto_open(msg2)) is False

    # Regresi: callback select harus ber-arity 1 (discord.py 2.7 memanggilnya
    # dengan (interaction) saja, data = dict) dan preset harus benar-benar berganti.
    class FakeMsg2:
        def __init__(self):
            self.edits = []

        async def edit(self, **kwargs):
            self.edits.append(kwargs)

    class FakeInt:
        def __init__(self):
            self.type = discord.InteractionType.component
            self.data = {"component_type": 3, "custom_id": "bw:preset", "values": ["Noir"]}
            self.response = FakeResp()
            self.message = FakeMsg2()
            self.user = Author()

    class FakeResp:
        def __init__(self):
            self.deferred = None

        def is_done(self):
            return False

        async def defer(self, **kwargs):
            self.deferred = kwargs

    import inspect

    sig = inspect.signature(view.preset_select.callback)
    assert len(sig.parameters) == 1, f"callback select arity salah: {sig}"
    inter = FakeInt()
    asyncio.run(view.preset_select.callback(inter))
    assert view.preset == "Noir", view.preset
    assert view.output[:8] == b"\x89PNG\r\n\x1a\n"
    assert inter.message.edits and inter.message.edits[0]["attachments"] == []
    assert inter.response.deferred == {}

    # Regresi: Apply/Download harus publik (bukan ephemeral) dan preview
    # panel ikut di-refresh lewat edit pesan.
    class FakeFollowup:
        def __init__(self):
            self.sent = []

        async def send(self, *a, **k):
            self.sent.append(k)

    class FakeInt2:
        def __init__(self):
            self.type = discord.InteractionType.component
            self.data = {"component_type": 2, "custom_id": "bw:apply", "component_type_": 2}
            self.response = FakeResp()
            self.message = FakeMsg2()
            self.followup = FakeFollowup()
            self.user = Author()

    view.preset = "Vintage"
    btn_apply = next(c for c in view.children if getattr(c, "custom_id", None) == "bw:apply")
    btn_dl = next(c for c in view.children if getattr(c, "custom_id", None) == "bw:download")
    it2 = FakeInt2()
    asyncio.run(btn_apply.callback(it2))
    assert it2.response.deferred == {}
    assert it2.message.edits, "Apply tidak me-refresh preview panel"
    assert it2.followup.sent and it2.followup.sent[0]["ephemeral"] is False
    assert it2.followup.sent[0]["file"].filename == "bw-edited.png"
    it3 = FakeInt2()
    asyncio.run(btn_dl.callback(it3))
    assert it3.followup.sent and it3.followup.sent[0]["ephemeral"] is False
    print("PASS apply/download: preview panel refresh, hasil dikirim publik (bukan ephemeral)")
    print("PASS callback select: arity 1, preset berganti, preview di-render & pesan di-edit")
    print("PASS view wiring: 4 komponen, 7 opsi preset, preview dibuat, pesan tanpa foto diabaikan:", labels)


if __name__ == "__main__":
    fns = [
        test_presets, test_custom_validation, test_corrupt, test_oversize,
        test_overres, test_exif_and_alpha, test_view_wiring,
    ]
    failed = 0
    for fn in fns:
        try:
            fn()
        except Exception as exc:
            failed += 1
            print(f"FAIL {fn.__name__}: {type(exc).__name__}: {exc}")
    sys.exit(1 if failed else 0)
