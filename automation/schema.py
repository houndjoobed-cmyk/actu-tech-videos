"""Pydantic schemas for neo-brutalist storyboard generation and validation."""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field, field_validator, model_validator

SceneType = Literal[
    "hook",
    "cards4",
    "levels",
    "checklist",
    "big_stat",
    "ranking_bars",
    "versus",
    "limitation",
    "callout",
    "outro",
    "shot",
    "window",
    "terminal",
    "grid",
    "chapters",
    "rewind",
    "toggle",
]

VideoMode = Literal["news", "concept", "chibi", "story3d", "pop", "docu", "saas", "montage"]

VIDEO_MODE_LABELS: dict[str, str] = {
    "news": "Actu Cinéma (9:16)",
    "concept": "Concept UI (9:16)",
    "chibi": "Tuto Chibi (9:16)",
    "story3d": "Story 3D Cutaway (9:16)",
    "pop": "Pop Mascotte (9:16)",
    "docu": "Docu Éditorial (9:16)",
    "saas": "Produit SaaS",
    "montage": "Studio Montage (9:16)",
}

ColorName = Literal["ink", "red", "white"]
PaletteName = Literal["yellow", "green", "peach", "blue", "white", "orange", "red", "gray"]
IconName = Literal["code", "api", "ai", "chart", "shield", "flask", "star", "rocket", "phone"]
MascotExpr = Literal["wink", "happy", "smug", "worry"]


class SceneSpec(BaseModel):
    """Single scene specification inside a storyboard."""

    id: str = Field(..., pattern=r"^s\d{2}$")
    type: SceneType
    tts: str = Field(..., min_length=5, max_length=500)
    display: str = Field(..., min_length=5, max_length=500)
    kicker: str = Field(default="", max_length=60)
    title_lines: list[list[tuple[str, ColorName]]] = Field(default_factory=list)
    data: dict[str, Any] = Field(default_factory=dict)

    @field_validator("tts", "display", "kicker", mode="before")
    @classmethod
    def _strip_text(cls, value: Any) -> str:
        return str(value or "").strip()

    @field_validator("title_lines", mode="before")
    @classmethod
    def _normalize_title_lines(cls, value: Any) -> list[list[tuple[str, ColorName]]]:
        if not value:
            return []
        normalized: list[list[tuple[str, ColorName]]] = []
        for line in value:
            if not isinstance(line, list):
                continue
            if (
                len(line) == 2
                and isinstance(line[0], str)
                and isinstance(line[1], str)
                and line[1].strip().lower() in ("ink", "red", "white")
            ):
                txt = line[0].strip()
                col = line[1].strip().lower()
                if txt:
                    normalized.append([(txt, col)])  # type: ignore[arg-type]
                continue
            seg_list: list[tuple[str, ColorName]] = []
            for seg in line:
                if isinstance(seg, (list, tuple)) and len(seg) >= 2:
                    txt = str(seg[0]).strip()
                    col = str(seg[1]).strip().lower()
                    if col not in ("ink", "red", "white"):
                        col = "ink"
                    if txt:
                        seg_list.append((txt, col))  # type: ignore[arg-type]
                elif isinstance(seg, str):
                    txt = seg.strip()
                    if txt.lower() in ("ink", "red", "white") and seg_list:
                        prev_txt, _ = seg_list[-1]
                        seg_list[-1] = (prev_txt, txt.lower())  # type: ignore[arg-type]
                    elif txt and txt.lower() not in ("ink", "red", "white"):
                        seg_list.append((txt, "ink"))
            if seg_list:
                normalized.append(seg_list)
        return normalized[:3]


class SocialMetadata(BaseModel):
    """Metadata used when sending to Telegram and publishing to social platforms."""

    title: str = Field(..., min_length=3, max_length=100)
    caption: str = Field(..., min_length=10, max_length=1200)
    hashtags: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)

    @field_validator("hashtags", mode="before")
    @classmethod
    def _normalize_hashtags(cls, value: Any) -> list[str]:
        if not value:
            return []
        cleaned: list[str] = []
        for tag in value:
            t = str(tag).strip().replace(" ", "")
            if not t:
                continue
            if not t.startswith("#"):
                t = f"#{t}"
            if t not in cleaned:
                cleaned.append(t)
        return cleaned[:10]


class VideoStoryboard(BaseModel):
    """Complete storyboard defining one video and its social copy across all 8 formats."""

    video_id: str = Field(..., min_length=4, max_length=64)
    mode: VideoMode
    aspect_ratio: Literal["9:16", "16:9"] = Field(default="9:16")
    topic: str = Field(..., min_length=3, max_length=300)
    version: int = Field(default=1, ge=1)
    created_at: str
    social: SocialMetadata
    context_assets: dict[str, Any] = Field(default_factory=dict)
    scenes: list[SceneSpec] = Field(..., min_length=1, max_length=16)

    @model_validator(mode="after")
    def _validate_structure(self) -> "VideoStoryboard":
        if self.mode in ("news", "concept", "pop", "chibi", "docu", "saas") and len(self.scenes) < 5:
            raise ValueError(f"Le format '{self.mode}' nécessite au moins 5 scènes.")
        if self.mode in ("news", "concept", "pop") and self.scenes[-1].type != "outro":
            raise ValueError("La dernière scène du storyboard doit obligatoirement être de type 'outro'.")
        expected_ids = [f"s{i:02d}" for i in range(1, len(self.scenes) + 1)]
        for scene, expected_id in zip(self.scenes, expected_ids):
            scene.id = expected_id
        return self


def build_outro_scene(
    scene_id: str,
    brand: dict[str, Any],
    mode: str = "concept",
    formal: bool | None = None,
) -> SceneSpec:
    """Create the standardized brand outro scene from config/brand.json."""
    line1 = str(brand.get("outro_line_1", "ACTU TECH")).upper()
    line2 = str(brand.get("outro_line_2", "IA & CYBERSÉCURITÉ")).upper()
    tagline = str(brand.get("outro_tagline", "Veille IA, Cyber & Concepts Tech"))
    cta = str(brand.get("outro_cta", "S'ABONNER")).upper()
    mascot_label = str(brand.get("outro_mascot_label", "IA"))[:3]

    use_formal = formal if formal is not None else (mode == "news")
    if use_formal:
        spoken = "Abonnez-vous à Actu Tech, IA & Cybersécurité, pour ne rien rater chaque jour."
        emphasis = "abonnez-vous."
    else:
        spoken = "Abonne-toi à Actu Tech, IA & Cybersécurité, pour ne rien rater chaque jour."
        emphasis = "abonne-toi."

    return SceneSpec(
        id=scene_id,
        type="outro",
        tts=spoken,
        display=spoken,
        kicker="",
        title_lines=[[(line1, "white")], [(line2, "white")]],
        data={
            "line1": line1,
            "line2": line2,
            "tagline": tagline,
            "cta": cta,
            "mascot_label": mascot_label,
            "emphasis_word": emphasis,
        },
    )
