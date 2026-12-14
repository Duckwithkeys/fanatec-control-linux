"""JSON profile management with built-in starter sim-racing presets."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict

PROFILES_DIR = Path.home() / ".config" / "fanatec-control-linux" / "profiles"

STARTER_PROFILES: Dict[str, Dict[str, int]] = {
    "BeamNG.drive (900° Balanced)": {
        "SEN": 900, "FF": 80, "FFS": 1, "NDP": 25, "NFR": 5, "NIN": 5,
        "INT": 6, "FEI": 90, "FOR": 100, "SPR": 100, "DPR": 100, "FUL": 60, "brF": 50,
    },
    "Formula / F1 (360° Crisp)": {
        "SEN": 360, "FF": 85, "FFS": 1, "NDP": 20, "NFR": 0, "NIN": 0,
        "INT": 4, "FEI": 100, "FOR": 100, "SPR": 100, "DPR": 100, "FUL": 75, "brF": 60,
    },
    "GT3 / Track (540°)": {
        "SEN": 540, "FF": 85, "FFS": 1, "NDP": 25, "NFR": 3, "NIN": 3,
        "INT": 6, "FEI": 100, "FOR": 100, "SPR": 100, "DPR": 100, "FUL": 70, "brF": 55,
    },
    "Drift / Rally (900° Fast)": {
        "SEN": 900, "FF": 75, "FFS": 1, "NDP": 10, "NFR": 0, "NIN": 0,
        "INT": 3, "FEI": 90, "FOR": 100, "SPR": 100, "DPR": 50, "FUL": 50, "brF": 45,
    },
    "Assetto Corsa - F1 / Open-Wheel (360°)": {
        "SEN": 360, "FF": 100, "FFS": 1, "NDP": 15, "NFR": 2, "NIN": 0,
        "INT": 2, "FEI": 100, "FOR": 100, "SPR": 100, "DPR": 100, "FUL": 75, "brF": 65,
    },
    "Assetto Corsa - GT3 / Track (540°)": {
        "SEN": 540, "FF": 100, "FFS": 1, "NDP": 20, "NFR": 3, "NIN": 2,
        "INT": 3, "FEI": 100, "FOR": 100, "SPR": 100, "DPR": 100, "FUL": 65, "brF": 55,
    },
    "Assetto Corsa - Street / Auto (900°)": {
        "SEN": 900, "FF": 100, "FFS": 1, "NDP": 20, "NFR": 3, "NIN": 3,
        "INT": 4, "FEI": 100, "FOR": 100, "SPR": 100, "DPR": 100, "FUL": 55, "brF": 50,
    },
    "Assetto Corsa EVO (1080°)": {
        "SEN": 1080, "FF": 100, "FFS": 1, "NDP": 20, "NFR": 3, "NIN": 0,
        "INT": 3, "FEI": 100, "FOR": 100, "SPR": 100, "DPR": 100, "FUL": 50, "brF": 55,
    },
    "Assetto Corsa Rally (540°)": {
        "SEN": 540, "FF": 100, "FFS": 0, "NDP": 15, "NFR": 5, "NIN": 0,
        "INT": 2, "FEI": 100, "FOR": 100, "SPR": 100, "DPR": 100, "FUL": 60, "brF": 55,
    },
    "Forza Horizon 6 (900°)": {
        "SEN": 900, "FF": 100, "FFS": 1, "NDP": 25, "NFR": 5, "NIN": 5,
        "INT": 4, "FEI": 90, "FOR": 100, "SPR": 100, "DPR": 100, "FUL": 60, "brF": 50,
    },
}


class ProfileManager:
    def __init__(self) -> None:
        self.profiles_dir = PROFILES_DIR
        try:
            self.profiles_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            self.profiles_dir = Path(__file__).resolve().parent.parent / "profiles"
            self.profiles_dir.mkdir(parents=True, exist_ok=True)
        self._ensure_starters()

    def _ensure_starters(self) -> None:
        for name, values in STARTER_PROFILES.items():
            path = self.profiles_dir / f"{self._slug(name)}.json"
            if not path.exists():
                self.save(name, values)

    @staticmethod
    def _slug(name: str) -> str:
        safe = "".join(c if c.isalnum() or c in " -_()" else "_" for c in name).strip()
        return safe or "Profile"

    def list_profiles(self) -> Dict[str, Dict[str, int]]:
        result: Dict[str, Dict[str, int]] = {}
        for p in sorted(self.profiles_dir.glob("*.json")):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                name = data.get("name", p.stem)
                values = {k: int(v) for k, v in data.get("values", {}).items()}
                result[name] = values
            except Exception:
                continue
        return result

    def save(self, name: str, values: Dict[str, int]) -> Path:
        path = self.profiles_dir / f"{self._slug(name)}.json"
        payload = {"name": name, "values": values}
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return path

    def delete(self, name: str) -> bool:
        path = self.profiles_dir / f"{self._slug(name)}.json"
        if path.exists():
            path.unlink()
            return True
        return False
