from pathlib import Path

from vericlaim.schemas.claim import Attachment, AttachmentType
from vericlaim.schemas.errors import IngestionIssue, IngestionIssueCode


def validate_attachment_file(attachment: Attachment) -> IngestionIssue | None:
    """Vérifie l'existence et la lisibilité d'une pièce jointe."""
    path: Path = attachment.resolved_path

    if not path.exists() or not path.is_file():
        attachment.exists = False
        attachment.is_readable = False
        return IngestionIssue(
            code=IngestionIssueCode.MISSING_FILE,
            file_path=attachment.raw_path,
            message=f"Pièce jointe introuvable : {attachment.raw_path}",
        )

    attachment.exists = True
    attachment.size_bytes = path.stat().st_size

    if attachment.size_bytes == 0:
        attachment.is_readable = False
        return IngestionIssue(
            code=IngestionIssueCode.UNREADABLE_FILE,
            file_path=attachment.raw_path,
            message=f"Pièce jointe vide (0 octet) : {attachment.raw_path}",
        )

    try:
        with path.open("rb") as f:
            f.read(16)
        attachment.is_readable = True
    except OSError as exc:
        attachment.is_readable = False
        return IngestionIssue(
            code=IngestionIssueCode.UNREADABLE_FILE,
            file_path=attachment.raw_path,
            message=f"Impossible de lire {attachment.raw_path} : {exc}",
        )

    if attachment.file_type == AttachmentType.UNKNOWN:
        return IngestionIssue(
            code=IngestionIssueCode.UNSUPPORTED_ATTACHMENT,
            file_path=attachment.raw_path,
            message=f"Format de fichier non supporté : {attachment.raw_path}",
        )

    return None