#!/usr/bin/env python3
"""Download high-resolution official Fanatec product PNGs from Fanatec's CDN."""

import urllib.request
from pathlib import Path

ASSETS = Path(__file__).resolve().parent.parent / "assets"
ASSETS.mkdir(parents=True, exist_ok=True)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0 Safari/537.36",
}

DIRECT_URLS = {
    "wheelbase_csdd": [
        "https://res.cloudinary.com/fanatec-pwa/image/upload/c_fit,q_auto,w_600/products/Wheel-Bases/CS_DD/cs_dd-01.png",
    ],
    "pedals_csl": [
        "https://res.cloudinary.com/fanatec-pwa/image/upload/c_fit,q_auto,w_600/products/Pedals/CSL_P/csl_p-01.png",
    ],
    "wheel_flat2_v2": [
        "https://res.cloudinary.com/fanatec-pwa/image/upload/c_fit,q_auto,w_600/products/Steering-Wheels/SW_CS_FL2_V2/SW_CS_FL2_V2-01.png",
    ],
    "wheel_csl_p1_v2": [
        "https://res.cloudinary.com/fanatec-pwa/image/upload/c_fit,q_auto,w_600/products/Steering-Wheels/CSL_SW_P1_V2R_QR2L/CSL_SW_P1_V2R-01.png",
    ],
    "wheel_formula_v2": [
        "https://res.cloudinary.com/fanatec-pwa/image/upload/c_fit,q_auto,w_600/products/Steering-Wheels/CS_SW_F_V2_5/CS_SW_F_V2_5-01.png",
        "https://res.cloudinary.com/fanatec-pwa/image/upload/c_fit,q_auto,w_600/products/Steering-Wheels/CS_SW_F_V2_5X/CS_SW_F_V2_5X-01.png",
        "https://res.cloudinary.com/fanatec-pwa/image/upload/c_fit,q_auto,w_600/products/Steering-Wheels/CS_SW_F_V2_5X_QR2/CS_SW_F_V2_5X-01.png",
        "https://res.cloudinary.com/fanatec-pwa/image/upload/c_fit,q_auto,w_600/products/Steering-Wheels/CS_SW_F_V2_5_QR2/CS_SW_F_V2_5-01.png",
        "https://res.cloudinary.com/fanatec-pwa/image/upload/c_fit,q_auto,w_600/products/Steering-Wheels/CS_SW_F_V2/CS_SW_F_V2-01.png",
        "https://res.cloudinary.com/fanatec-pwa/image/upload/c_fit,q_auto,w_600/products/Steering-Wheels/SW_CS_F_V2_5/SW_CS_F_V2_5-01.png",
    ],
}


def main() -> None:
    for name, urls in DIRECT_URLS.items():
        saved = False
        for url in urls:
            try:
                req = urllib.request.Request(url, headers=HEADERS)
                with urllib.request.urlopen(req, timeout=20) as resp:
                    raw = resp.read()
                out = ASSETS / f"{name}.png"
                out.write_bytes(raw)
                print(f"[OK] {name} -> {out} ({len(raw)} bytes) from {url}")
                saved = True
                break
            except Exception as exc:
                print(f"[TRY] {name} ({url}): {exc}")
        if not saved:
            print(f"[MISS] {name}")


if __name__ == "__main__":
    main()
