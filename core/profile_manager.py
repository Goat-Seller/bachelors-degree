import json
import re
import unicodedata
from pathlib import Path
from typing import Dict, List, Optional

from core.models import PlotterProfile


class ProfileManager:
    """Zarządza zapisem, odczytem i usuwaniem profili ploterów w formacie JSON."""

    def __init__(self, profiles_dir: str | Path = "profiles") -> None:
        self.profiles_dir = Path(profiles_dir)
        self.profiles_dir.mkdir(parents=True, exist_ok=True)
        self._ensure_default_profiles()

    def _ensure_default_profiles(self) -> None:
        """Tworzy domyślne profile startowe, jeśli katalog jest pusty."""
        if any(self.profiles_dir.glob("*.json")):
            return

        defaults = [
            PlotterProfile(
                name="Ploter A4 (Serwo PWM)",
                workspace_width_mm=210.0,
                workspace_height_mm=297.0,
                origin_mode="center",
                margin_mm=10.0,
                nib_width_mm=0.4,
                travel_feed_rate=3000,
                draw_feed_rate=1200,
                pen_mode="servo",
                servo_up_cmd="M5",
                servo_down_cmd="M3 S90",
                pen_dwell_s=0.15,
            ),
            PlotterProfile(
                name="Frezarka / Ploter 3018 (Oś Z)",
                workspace_width_mm=300.0,
                workspace_height_mm=180.0,
                origin_mode="bottom_left",
                margin_mm=8.0,
                nib_width_mm=0.5,
                travel_feed_rate=2000,
                draw_feed_rate=800,
                pen_mode="z_axis",
                z_up_mm=4.0,
                z_down_mm=0.0,
                z_feed_rate=500,
                pen_dwell_s=0.0,
            ),
        ]
        for profile in defaults:
            self.save_profile(profile)

    @staticmethod
    def _slugify(name: str) -> str:
        """
            Zamienia nazwę profilu na bezpieczną nazwę pliku.
            'Ploter A4 (Oś Z)' -> 'ploter_a4_os_z'
        """
        normalized = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
        slug = re.sub(r"[^a-zA-Z0-9]+", "_", normalized.lower()).strip("_")
        return slug or "custom_profile"

    def _get_file_path(self, profile_name: str) -> Path:
        return self.profiles_dir / f"{self._slugify(profile_name)}.json"

    def list_profiles(self) -> List[str]:
        """Zwraca posortowaną listę nazw dostępnych profili."""
        names: List[str] = []
        for path in sorted(self.profiles_dir.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                names.append(data.get("name", path.stem))
            except (json.JSONDecodeError, OSError):
                continue
        return names

    def load_all(self) -> Dict[str, PlotterProfile]:
        """Wczytuje wszystkie poprawne profile jako słownik {PlotterProfile}."""
        profiles: Dict[str, PlotterProfile] = {}
        for path in sorted(self.profiles_dir.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                profile = PlotterProfile.from_dict(data)
                profiles[profile.name] = profile
            except (json.JSONDecodeError, OSError, TypeError, ValueError) as exc:
                print(f"[OSTRZEŻENIE] Pominięto uszkodzony profil {path.name}: {exc}")
        return profiles

    def load_profile(self, name: str) -> Optional[PlotterProfile]:
        """Wczytuje pojedynczy profil po jego nazwie."""
        profiles = self.load_all()
        return profiles.get(name)

    def save_profile(self, profile: PlotterProfile) -> Path:
        """Zapisuje profil do pliku JSON i zwraca ścieżkę zapisu."""
        file_path = self._get_file_path(profile.name)
        file_path.write_text(
            json.dumps(profile.to_dict(), indent=4, ensure_ascii=False),
            encoding="utf-8",
        )
        return file_path

    def delete_profile(self, name: str) -> bool:
        """Usuwa profil po nazwie."""
        all_profiles = self.load_all()
        if len(all_profiles) <= 1 or name not in all_profiles:
            return False

        file_path = self._get_file_path(name)
        if file_path.exists():
            file_path.unlink()
            return True
        return False