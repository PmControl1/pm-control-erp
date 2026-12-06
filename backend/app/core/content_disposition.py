"""Content-Disposition headers that survive non-ASCII document names.

Export endpoints used to build the header from
``name.encode("ascii", errors="replace")``, which turns every character outside
ASCII into a question mark. A Leistungsverzeichnis called "Bürogebäude Frankfurt
Europaviertel" was offered to the browser as ``B?rogeb?ude Frankfurt
Europaviertel.X84``, and because ``?`` is not a legal filename character on
Windows the browser then saved it as ``B_rogeb_ude...``. Every German, French,
Spanish, Turkish and Chinese name came out damaged.

RFC 6266 solved this: send the ASCII form under ``filename`` for very old
clients, and the real UTF-8 name under ``filename*`` using the RFC 5987
encoding. Every browser in use prefers ``filename*`` when both are present.
"""

from urllib.parse import quote

__all__ = [
    "ACTIVE_CONTENT_TYPES",
    "ascii_fallback_name",
    "attachment_disposition",
    "is_active_content",
    "may_serve_inline",
]

# Types a browser runs script in when it opens them as a page. An uploaded file
# of one of these kinds, served from the app's own origin and opened directly,
# is stored XSS: an ``<svg onload=...>`` or an ``.html`` page runs with the
# viewer's session. They are always downloaded, never displayed (AUD-025).
ACTIVE_CONTENT_TYPES = frozenset(
    {
        "text/html",
        "application/xhtml+xml",
        "image/svg+xml",
        "text/xml",
        "application/xml",
        "application/xslt+xml",
        "text/xsl",
        "multipart/related",
        "message/rfc822",
        "application/x-mimearchive",
    }
)
_ACTIVE_EXTENSIONS = frozenset(
    {
        ".htm",
        ".html",
        ".shtml",
        ".xht",
        ".xhtml",
        ".svg",
        ".svgz",
        ".xml",
        ".xsl",
        ".xslt",
        ".mht",
        ".mhtml",
    }
)
_INLINE_FAMILIES = frozenset({"image", "video", "audio"})

# Characters that are illegal in a filename on Windows, plus the separators that
# would let a name escape its directory. Replaced rather than stripped so two
# different names cannot collapse into one.
_ILLEGAL = '<>:"/\\|?*'


def ascii_fallback_name(name: str) -> str:
    """The lossy ASCII form, for the plain ``filename`` parameter.

    Latin letters keep their base form (``ü`` becomes ``u``) instead of becoming
    a question mark, so the fallback stays readable for the clients that use it.
    """
    import unicodedata

    decomposed = unicodedata.normalize("NFKD", name)
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    ascii_only = stripped.encode("ascii", errors="replace").decode("ascii")
    cleaned = "".join("_" if c in _ILLEGAL else c for c in ascii_only).strip()
    # A name written entirely in a script with no Latin decomposition (Chinese,
    # Japanese, Korean) leaves nothing but underscores. That is a legal filename
    # and a useless one, so name it instead. The real name still travels in
    # `filename*`, which is what every current browser reads.
    if not any(c.isalnum() for c in cleaned):
        return "download"
    return cleaned


def is_active_content(media_type: str | None = None, filename: str | None = None) -> bool:
    """True when a browser would run script in this file if it opened it."""
    if media_type and media_type.split(";", 1)[0].strip().lower() in ACTIVE_CONTENT_TYPES:
        return True
    if filename:
        dot = filename.rfind(".")
        if dot != -1 and filename[dot:].lower() in _ACTIVE_EXTENSIONS:
            return True
    return False


def may_serve_inline(media_type: str | None, filename: str | None = None) -> bool:
    """Whether a file may be displayed in the browser instead of downloaded.

    Only images, video and audio are displayed, and never one that can carry
    script: an SVG is an image to the browser and a page when opened on its own.
    """
    if not media_type or media_type.split("/", 1)[0].lower() not in _INLINE_FAMILIES:
        return False
    return not is_active_content(media_type, filename)


def attachment_disposition(filename: str, *, inline: bool = False) -> str:
    """Build a Content-Disposition that carries `filename` intact.

    `filename` is the full name including its extension. The caller does not need
    to sanitise it; both parameters are derived here.

    `inline` switches the disposition type for the surfaces that display a
    document in the browser rather than downloading it: a scanned invoice, a
    published record. It changes only that word. The filename handling is the
    same either way, which is the point of it living here: an inline
    disposition used to be a separate helper, and the separation is why one of
    the two carried the fallback fix and the other did not.

    A name with an active extension (``.svg``, ``.html``...) is always an
    attachment, whatever `inline` says (see ``ACTIVE_CONTENT_TYPES``).
    """
    disposition = "inline" if inline and not is_active_content(filename=filename) else "attachment"
    safe = ascii_fallback_name(filename)
    # quote() leaves RFC 5987's attr-char set alone and percent-encodes the rest.
    encoded = quote(filename, safe="")
    return f"{disposition}; filename=\"{safe}\"; filename*=UTF-8''{encoded}"
