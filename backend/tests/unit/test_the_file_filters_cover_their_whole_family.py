"""AUD-127: the file manager's "Images" filter found JPEGs only, and Office files showed as ZIP.

``?extension=`` took one extension, so the Images pill sent ``jpg`` and a folder
of PNG site photos filtered to nothing (Office sent ``xlsx``, CAD ``dwg``). It
takes a comma-separated list now. And an upload stores what the content
sniffer saw, which for an .xlsx is the ZIP container, so the list labelled a
spreadsheet ``application/zip``.
"""

from __future__ import annotations

import pytest

from app.modules.projects.file_manager_service import _display_mime, wanted_extensions


@pytest.mark.parametrize(
    ("raw", "wanted"),
    [
        (None, set()),
        ("", set()),
        ("jpg", {"jpg"}),
        (".PNG", {"png"}),
        ("jpg,jpeg, png,,webp", {"jpg", "jpeg", "png", "webp"}),
    ],
)
def test_one_extension_or_a_list(raw: str | None, wanted: set[str]) -> None:
    assert wanted_extensions(raw) == wanted


@pytest.mark.parametrize(
    ("name", "stored", "shown"),
    [
        ("Ведомост.xlsx", "application/zip", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        (
            "Протокол.docx",
            "application/octet-stream",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ),
        ("site.png", "image/png", "image/png"),
        # A real ZIP stays a ZIP, and a type the sniffer was sure of wins over the name.
        ("drawings.zip", "application/zip", "application/zip"),
        ("scan.pdf", "image/tiff", "image/tiff"),
    ],
)
def test_a_container_type_gives_way_to_the_extension(name: str, stored: str, shown: str) -> None:
    assert _display_mime(name, stored) == shown


async def test_the_listing_keeps_every_extension_asked_for(monkeypatch) -> None:
    from app.modules.projects import file_manager_service as fm
    from app.modules.projects.file_manager_schemas import FileRow

    rows = [
        FileRow(
            id=str(i),
            kind="photo",
            name=name,
            project_id="p",
            extension=name.rsplit(".", 1)[1],
            physical_path=name,
            relative_path=name,
        )
        for i, name in enumerate(["a.jpg", "b.png", "c.heic", "d.pdf"])
    ]

    async def _photos(_session, _project_id):
        return list(rows)

    monkeypatch.setattr(fm, "_collect_photos", _photos)

    # A system call (no user) so only the extension filter is under test.
    listing = await fm.list_project_files(None, "p", category="photo", extension="jpg,png,heic")

    assert sorted(r.name for r in listing.items) == ["a.jpg", "b.png", "c.heic"]
