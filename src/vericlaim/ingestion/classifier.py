from pathlib import Path

from vericlaim.schemas.claim import AttachmentType

EXTENSION_MAP: dict[str, AttachmentType] = {
    ".jpg": AttachmentType.IMAGE,
    ".jpeg": AttachmentType.IMAGE,
    ".png": AttachmentType.IMAGE,
    ".svg": AttachmentType.IMAGE,
    ".webp": AttachmentType.IMAGE,
    ".pdf": AttachmentType.PDF,
    ".txt": AttachmentType.TEXT,
    ".md": AttachmentType.TEXT,
    ".mp3": AttachmentType.AUDIO,
    ".wav": AttachmentType.AUDIO,
    ".m4a": AttachmentType.AUDIO,
}


def classify_attachment(file_path: str | Path, declared_type: str | None = None) -> AttachmentType:
    """Identifie le type d'une pièce jointe via son extension, avec repli sur le type déclaré."""
    ext = Path(file_path).suffix.lower()
    if ext in EXTENSION_MAP:
        return EXTENSION_MAP[ext]

    if declared_type:
        try:
            return AttachmentType(declared_type.lower())
        except ValueError:
            pass

    return AttachmentType.UNKNOWN