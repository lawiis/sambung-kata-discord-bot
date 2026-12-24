"""Setting bot yang bisa diubah lewat dashboard web dan disimpan ke data/settings.json."""

import json
import re
import threading
from pathlib import Path
from typing import Any

SETTINGS_FILE = Path("data/settings.json")

VALID_MODES = ("prefix", "suffix", "contains")
VALID_SORTS = ("az", "short", "long", "hard")
SAFE_PREFIX_CHARS = "!?.-+$*#@&%~^"

# Bobot bawaan huruf akhir untuk urutan "Tersulit".
# Nilai ini juga dikirim ke Rust core supaya engine Python dan Rust selalu sepakat.
DEFAULT_WEIGHTS: dict[str, int] = {
    "x": 100,
    "q": 95,
    "z": 90,
    "v": 80,
    "f": 75,
    "w": 70,
    "y": 65,
    "k": 55,
    "j": 50,
}

DEFAULT_SETTINGS: dict[str, Any] = {
    "page_size": 24,
    "default_mode": "prefix",
    "default_sort": "short",
    "min_query_length": 1,
    "command_prefix": "!",
    "auto_panel_on_ready": True,
    "api_validation": True,
    "api_url": "https://contek-sambung-kata.vercel.app/api/kamus",
    "difficulty_weights": dict(DEFAULT_WEIGHTS),
    "embed": {
        "panel_color": "#5865f2",
        "result_color": "#5865f2",
        "empty_color": "#e67e22",
        "panel_title": "Sambung Kata Helper",
        "panel_description": (
            "Pilih mode dan urutan pencarian lewat menu di bawah.\n"
            "Setelah itu, kirim 1 atau lebih huruf di channel ini (contoh: `k`, `ks`, `ng`).\n"
            "Shortcut cepat: `awalan:ks`, `akhiran:ng`, `cari:ks`."
        ),
        "result_title": "Hasil {mode}: `{query}`",
        "empty_hint": "Tips: coba mode Mengandung (cari:kata) atau periksa data/kamus.json.",
        "footer_credit": "Sambung Kata Helper",
    },
    "converter": {
        "enabled": True,
        "max_mb": 10,
        "quality": 90,
    },
    "bw_studio": {
        "enabled": True,
        "auto_detect": True,
        "max_mb": 8,
        "max_megapixels": 20,
        "default_params": {
            "brightness": 105,
            "contrast": 125,
            "grain": 35,
            "sharpness": 120,
        },
        "random_ranges": {
            "brightness": [85, 125],
            "contrast": [90, 220],
            "grain": [10, 90],
            "sharpness": [60, 200],
        },
    },
    "dashboard": {
        "host": "127.0.0.1",
        "port": 8787,
    },
}

TEXT_LIMITS = {
    "panel_title": 120,
    "panel_description": 900,
    "result_title": 160,
    "empty_hint": 400,
    "footer_credit": 120,
}

# Batas tiap parameter efek B&W Studio (dipakai default_params & random_ranges).
BW_PARAM_LIMITS = {
    "brightness": (0, 200),
    "contrast": (0, 300),
    "grain": (0, 100),
    "sharpness": (0, 300),
}

_lock = threading.Lock()
_cache: dict[str, Any] | None = None


def _clone(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _clone(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_clone(v) for v in value]
    return value


def _merge(base: dict, override: dict) -> dict:
    out = _clone(base)
    for key, value in override.items():
        if key in out and isinstance(out[key], dict) and isinstance(value, dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = _clone(value)
    return out


def validate(raw: Any) -> tuple[dict[str, Any], list[str]]:
    """Bersihkan input dari dashboard. Mengembalikan (setting valid, daftar error)."""
    errors: list[str] = []
    if not isinstance(raw, dict):
        return {}, ["Payload harus berupa object JSON."]

    out = _clone(DEFAULT_SETTINGS)

    def take_int(key: str, lo: int, hi: int) -> None:
        if key not in raw:
            return
        value = raw[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            errors.append(f"`{key}` harus berupa angka.")
            return
        if not float(value).is_integer():
            errors.append(f"`{key}` harus bilangan bulat.")
            return
        number = int(value)
        if not lo <= number <= hi:
            errors.append(f"`{key}` harus di antara {lo} dan {hi}.")
            return
        out[key] = number

    def take_bool(key: str) -> None:
        if key not in raw:
            return
        if not isinstance(raw[key], bool):
            errors.append(f"`{key}` harus true/false.")
            return
        out[key] = raw[key]

    def take_choice(key: str, choices: tuple[str, ...]) -> None:
        if key not in raw:
            return
        value = raw[key]
        if not isinstance(value, str) or value not in choices:
            errors.append(f"`{key}` harus salah satu dari: {', '.join(choices)}.")
            return
        out[key] = value

    take_int("page_size", 4, 60)
    take_choice("default_mode", VALID_MODES)
    take_choice("default_sort", VALID_SORTS)
    take_int("min_query_length", 1, 8)
    take_bool("auto_panel_on_ready")
    take_bool("api_validation")

    if "command_prefix" in raw:
        prefix = raw["command_prefix"]
        if not isinstance(prefix, str) or not 1 <= len(prefix.strip()) <= 4:
            errors.append("`command_prefix` harus 1-4 karakter.")
        elif not all(ch in SAFE_PREFIX_CHARS for ch in prefix.strip()):
            errors.append(f"`command_prefix` hanya boleh karakter: {SAFE_PREFIX_CHARS}")
        else:
            out["command_prefix"] = prefix.strip()

    if "api_url" in raw:
        url = raw["api_url"]
        if not isinstance(url, str) or not re.fullmatch(r"https?://[^\s]{4,300}", url.strip()):
            errors.append("`api_url` harus URL http/https yang valid.")
        else:
            out["api_url"] = url.strip()

    if "difficulty_weights" in raw:
        weights = raw["difficulty_weights"]
        if not isinstance(weights, dict):
            errors.append("`difficulty_weights` harus berupa object huruf -> angka.")
        else:
            cleaned: dict[str, int] = {}
            for letter, value in weights.items():
                key = str(letter).strip().lower()
                if not re.fullmatch(r"[a-z]", key):
                    errors.append(f"Bobot `{letter}` bukan satu huruf a-z.")
                    continue
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    errors.append(f"Bobot `{key}` harus angka.")
                    continue
                number = int(value)
                if not 0 <= number <= 999:
                    errors.append(f"Bobot `{key}` harus 0-999.")
                    continue
                cleaned[key] = number
            if not errors:
                out["difficulty_weights"] = cleaned

    if "embed" in raw:
        embed = raw["embed"]
        if not isinstance(embed, dict):
            errors.append("`embed` harus berupa object.")
        else:
            cleaned_embed = _clone(out["embed"])
            for key, value in embed.items():
                if key not in cleaned_embed:
                    errors.append(f"Field embed `{key}` tidak dikenal.")
                    continue
                if not isinstance(value, str):
                    errors.append(f"`embed.{key}` harus teks.")
                    continue
                if key.endswith("_color"):
                    if not re.fullmatch(r"#[0-9a-fA-F]{6}", value.strip()):
                        errors.append(f"`embed.{key}` harus warna hex seperti `#2f5d4a`.")
                        continue
                    cleaned_embed[key] = value.strip().lower()
                else:
                    limit = TEXT_LIMITS.get(key, 400)
                    if len(value) > limit:
                        errors.append(f"`embed.{key}` maksimal {limit} karakter.")
                        continue
                    if key == "result_title" and ("{mode}" not in value or "{query}" not in value):
                        errors.append("`embed.result_title` harus memuat `{mode}` dan `{query}`.")
                        continue
                    cleaned_embed[key] = value
            out["embed"] = cleaned_embed

    if "converter" in raw:
        conv = raw["converter"]
        if not isinstance(conv, dict):
            errors.append("`converter` harus berupa object.")
        else:
            cleaned_conv = _clone(out["converter"])
            for key, value in conv.items():
                if key not in cleaned_conv:
                    errors.append(f"Field converter `{key}` tidak dikenal.")
                elif key == "enabled":
                    if not isinstance(value, bool):
                        errors.append("`converter.enabled` harus true/false.")
                    else:
                        cleaned_conv[key] = value
                elif key == "max_mb":
                    if isinstance(value, bool) or not isinstance(value, (int, float)) or not float(value).is_integer() or not 1 <= int(value) <= 25:
                        errors.append("`converter.max_mb` harus bilangan bulat 1-25.")
                    else:
                        cleaned_conv[key] = int(value)
                elif key == "quality":
                    if isinstance(value, bool) or not isinstance(value, (int, float)) or not float(value).is_integer() or not 1 <= int(value) <= 100:
                        errors.append("`converter.quality` harus bilangan bulat 1-100.")
                    else:
                        cleaned_conv[key] = int(value)
            out["converter"] = cleaned_conv

    if "bw_studio" in raw:
        bw = raw["bw_studio"]
        if not isinstance(bw, dict):
            errors.append("`bw_studio` harus berupa object.")
        else:
            cleaned_bw = _clone(out["bw_studio"])

            def bw_bool(key: str) -> None:
                if key in bw:
                    if not isinstance(bw[key], bool):
                        errors.append(f"`bw_studio.{key}` harus true/false.")
                    else:
                        cleaned_bw[key] = bw[key]

            def bw_int(key: str, lo: int, hi: int) -> None:
                if key not in bw:
                    return
                v = bw[key]
                if isinstance(v, bool) or not isinstance(v, (int, float)) or not float(v).is_integer():
                    errors.append(f"`bw_studio.{key}` harus bilangan bulat.")
                elif not lo <= int(v) <= hi:
                    errors.append(f"`bw_studio.{key}` harus di antara {lo} dan {hi}.")
                else:
                    cleaned_bw[key] = int(v)

            bw_bool("enabled")
            bw_bool("auto_detect")
            bw_int("max_mb", 1, 25)
            bw_int("max_megapixels", 1, 40)

            def bw_params(src: Any, field: str) -> None:
                if field not in src:
                    return
                block = src[field]
                if not isinstance(block, dict):
                    errors.append(f"`bw_studio.{field}` harus berupa object.")
                    return
                cleaned = _clone(out["bw_studio"][field])
                for key, value in block.items():
                    if key not in BW_PARAM_LIMITS:
                        errors.append(f"Field `{field}.{key}` tidak dikenal.")
                        continue
                    lo, hi = BW_PARAM_LIMITS[key]
                    if field == "default_params":
                        if isinstance(value, bool) or not isinstance(value, (int, float)) or not float(value).is_integer():
                            errors.append(f"`bw_studio.{field}.{key}` harus bilangan bulat.")
                            continue
                        if not lo <= int(value) <= hi:
                            errors.append(f"`bw_studio.{field}.{key}` harus di antara {lo} dan {hi}.")
                            continue
                        cleaned[key] = int(value)
                    else:  # random_ranges -> [min, max]
                        if (
                            not isinstance(value, list)
                            or len(value) != 2
                            or any(isinstance(x, bool) or not isinstance(x, (int, float)) or not float(x).is_integer() for x in value)
                        ):
                            errors.append(f"`bw_studio.{field}.{key}` harus [min, max] bilangan bulat.")
                            continue
                        a, b = int(value[0]), int(value[1])
                        if not (lo <= a <= hi and lo <= b <= hi):
                            errors.append(f"`bw_studio.{field}.{key}` harus dalam rentang {lo}-{hi}.")
                            continue
                        if a > b:
                            errors.append(f"`bw_studio.{field}.{key}` min tidak boleh lebih besar dari max.")
                            continue
                        cleaned[key] = [a, b]
                cleaned_bw[field] = cleaned

            bw_params(bw, "default_params")
            bw_params(bw, "random_ranges")
            out["bw_studio"] = cleaned_bw

    if "dashboard" in raw:
        dash = raw["dashboard"]
        if not isinstance(dash, dict):
            errors.append("`dashboard` harus berupa object.")
        else:
            cleaned_dash = _clone(out["dashboard"])
            if "port" in dash:
                port = dash["port"]
                if isinstance(port, bool) or not isinstance(port, (int, float)) or not float(port).is_integer():
                    errors.append("`dashboard.port` harus angka.")
                elif not 1024 <= int(port) <= 65535:
                    errors.append("`dashboard.port` harus 1024-65535.")
                else:
                    cleaned_dash["port"] = int(port)
            if "host" in dash:
                host = dash["host"]
                if not isinstance(host, str) or not re.fullmatch(r"[A-Za-z0-9.\-:]{3,64}", host.strip()):
                    errors.append("`dashboard.host` tidak valid.")
                else:
                    cleaned_dash["host"] = host.strip()
            out["dashboard"] = cleaned_dash

    return out, errors


def get_settings() -> dict[str, Any]:
    """Setting aktif (sudah digabung dengan bawaan). Selalu mengembalikan copy."""
    global _cache
    with _lock:
        if _cache is None:
            disk: dict[str, Any] = {}
            if SETTINGS_FILE.exists():
                try:
                    loaded = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
                    if isinstance(loaded, dict):
                        disk, _ = validate(loaded)
                except (OSError, ValueError):
                    disk = {}
            _cache = _merge(DEFAULT_SETTINGS, disk)
        return _clone(_cache)


def save_settings(raw: Any) -> tuple[dict[str, Any], list[str]]:
    """Validasi lalu simpan. Mengembalikan (setting tersimpan, error)."""
    global _cache
    cleaned, errors = validate(raw)
    if errors:
        return {}, errors

    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS_FILE.with_suffix(".json.tmp")
    tmp.write_bytes(json.dumps(cleaned, indent=2, ensure_ascii=False).encode("utf-8"))
    tmp.replace(SETTINGS_FILE)

    with _lock:
        _cache = _clone(cleaned)
    return _clone(cleaned), []


def reset_settings() -> dict[str, Any]:
    global _cache
    if SETTINGS_FILE.exists():
        SETTINGS_FILE.unlink()
    with _lock:
        _cache = None
    return get_settings()
