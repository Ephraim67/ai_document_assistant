"""
File content validation confirms a file's ACTUAL format matches its
claimed extension, instead of trusting the filename alone.

"""

import io
import zipfile


class FormatMismatchError(ValueError):
    """Raised when a file's actual content doesn't match its claimed extension."""


def _looks_like_pdf(raw: bytes) -> bool:
    return raw[:5] == b"%PDF-"


def _looks_like_office_zip(raw: bytes, required_entry_prefix: str) -> bool:
    """True if `raw` is a valid zip AND contains an entry under the given
    prefix — that's what distinguishes docx (word/) from pptx (ppt/)
    from plain zip files, since all three share the same PK\\x03\\x04
    zip signature.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            names = zf.namelist()
    except zipfile.BadZipFile:
        return False
    return any(name.startswith(required_entry_prefix) for name in names)


def _looks_like_text(raw: bytes, sample_size: int = 8192) -> bool:
   
    sample = raw[:sample_size]
    if b"\x00" in sample:
        return False
    for encoding in ("utf-8", "utf-8-sig", "latin-1"):
        try:
            sample.decode(encoding)
            return True
        except UnicodeDecodeError:
            continue
    return False



_CHECKERS = {
    ".pdf": _looks_like_pdf,
    ".docx": lambda raw: _looks_like_office_zip(raw, "word/"),
    ".pptx": lambda raw: _looks_like_office_zip(raw, "ppt/"),
    ".txt": _looks_like_text,
    ".md": _looks_like_text,
    ".csv": _looks_like_text,
}


def validate_file_content(extension: str, raw: bytes) -> None:
    """Raise FormatMismatchError if `raw`'s actual content doesn't match
    `extension`. Call this AFTER the extension whitelist check and the
    size-cap check, but BEFORE writing anything to storage — rejecting
    bad content early means never storing or billing for it.
    """
    checker = _CHECKERS.get(extension.lower())
    if checker is None:

        raise FormatMismatchError(f"No content validator for '{extension}'")

    if not raw:
        raise FormatMismatchError("File is empty")

    if not checker(raw):
        raise FormatMismatchError(
            f"File content does not match its '{extension}' extension "
            "(the file may be corrupted, empty, or mislabeled)"
        )