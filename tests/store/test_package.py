"""Il pacchetto della bottega: cosa entra, e cosa lo fa rifiutare tutto."""

from __future__ import annotations

import io
import json
import zipfile

import pytest

from jenny.store.package import (
    FORMAT,
    MAX_COVER_BYTES,
    PackageError,
    UnknownKindError,
    read_zip,
    write_zip,
)
from tests.store.support import SKILL_MD, app_zip, meta, skill_zip, zip_of


def test_a_skill_package_reads_and_leaves_the_bench_out() -> None:
    package = read_zip(skill_zip())
    assert package.id == "jenny.interview" and package.kind == "skill"
    assert package.name == "interview" and package.author == "jenny"
    assert set(package.payload) == {"SKILL.md"}
    assert package.cover is not None and package.cover[0] == "cover.svg"
    assert package.text("title", "it") == "Colloquio"
    assert package.text("title", "de") == "Interview"
    assert not package.has_code


def test_a_skill_may_carry_scripts_and_says_it_has_code() -> None:
    package = read_zip(zip_of({
        "package.json": json.dumps(meta("skill")),
        "payload/SKILL.md": SKILL_MD,
        "payload/scripts/count.py": "print(1)",
        "payload/references/guide.md": "more",
    }))
    assert package.has_code


@pytest.mark.parametrize("extra", [
    "payload/notes.txt",          # un nome che il tipo non ammette
    "payload/app/index.html",     # un file da app dentro una skill
    "secret.txt",                 # fuori dalle quattro cartelle
])
def test_one_file_too_many_refuses_the_whole_package(extra: str) -> None:
    with pytest.raises(PackageError):
        read_zip(zip_of({"package.json": json.dumps(meta("skill")),
                         "payload/SKILL.md": SKILL_MD, extra: "x"}))


@pytest.mark.parametrize("name", ["payload/../SKILL.md", "/payload/SKILL.md", "payload\\SKILL.md",
                                  "payload/./SKILL.md"])
def test_a_crooked_path_refuses_the_package(name: str) -> None:
    with pytest.raises(PackageError):
        read_zip(zip_of({"package.json": json.dumps(meta("skill")), name: SKILL_MD}))


def test_a_symbolic_link_refuses_the_package() -> None:
    data = zip_of({"package.json": json.dumps(meta("skill")), "payload/SKILL.md": SKILL_MD},
                  symlink="payload/references/link.md")
    with pytest.raises(PackageError) as err:
        read_zip(data)
    assert err.value.code == "bad_path"


def test_an_unknown_kind_is_skipped_not_broken() -> None:
    with pytest.raises(UnknownKindError):
        read_zip(zip_of({"package.json": json.dumps(meta("theme")), "payload/x.css": "a"}))


@pytest.mark.parametrize("bad", [
    {"id": "Interview"}, {"id": "jenny"}, {"id": "jenny.Interview"},
    {"version": "latest"}, {"format": "1"}, {"format": 0}, {"format": True}, {"hosts": ["https://example.com"]},
    {"summary": {"en": "x" * 161}}, {"title": {"english": "x"}},
    # Le lingue di un corso sono una lista ordinata: una mappa perderebbe la prima.
    {"languages": {"it": "Italiano"}}, {"languages": []},
    {"languages": [{"code": "ita", "name": "Italiano", "x": 1}]},
    {"languages": [{"code": "it", "name": "Italiano"}, {"code": "it", "name": "Italiano"}]},
])
def test_a_bad_manifest_is_refused(bad: dict) -> None:
    files = {"package.json": json.dumps(meta("skill", **bad)), "payload/SKILL.md": SKILL_MD}
    with pytest.raises(PackageError) as err:
        read_zip(zip_of(files))
    assert err.value.code == "bad_manifest"


def test_a_package_of_its_kind_needs_its_main_file() -> None:
    with pytest.raises(PackageError):
        read_zip(zip_of({"package.json": json.dumps(meta("app"))}))
    with pytest.raises(PackageError):
        read_zip(zip_of({"package.json": json.dumps(meta("flow")), "payload/flow.json": "{}"}))


def test_the_cover_has_a_ceiling() -> None:
    files = {"package.json": json.dumps(meta("skill")), "payload/SKILL.md": SKILL_MD,
             "listing/cover.png": b"x" * (MAX_COVER_BYTES + 1)}
    with pytest.raises(PackageError) as err:
        read_zip(zip_of(files))
    assert err.value.code == "too_big"


def test_an_app_carries_its_square_icon_and_a_skill_may_not() -> None:
    app = read_zip(app_zip())
    assert app.icon_image is not None and app.icon_image[0] == "icon.svg"
    assert read_zip(skill_zip()).icon_image is None


def test_the_icon_has_the_same_ceiling_as_the_cover() -> None:
    files = {"package.json": json.dumps(meta("skill")), "payload/SKILL.md": SKILL_MD,
             "listing/icon.png": b"x" * (MAX_COVER_BYTES + 1)}
    with pytest.raises(PackageError) as err:
        read_zip(zip_of(files))
    assert err.value.code == "too_big"


def test_writing_the_same_package_twice_gives_the_same_bytes() -> None:
    package = read_zip(app_zip())
    first = write_zip(package)
    assert write_zip(read_zip(first)) == first
    assert set(read_zip(first).payload) == {"app.json", "AGENT.md", "app/index.html"}


def test_a_written_package_says_its_format() -> None:
    """Un ``.jenny`` uscito dal telefono dice il suo formato: una Jenny futura sa come leggerlo."""
    written = write_zip(read_zip(skill_zip()))
    with zipfile.ZipFile(io.BytesIO(written)) as archive:
        assert json.loads(archive.read("package.json"))["format"] == FORMAT


def test_a_package_without_a_format_is_of_the_first_and_still_read() -> None:
    """Un ``.jenny`` di prima che il campo nascesse si legge; quel che se ne riscrive è
    del formato di oggi (``write_zip`` scrive sempre ``FORMAT``)."""
    assert read_zip(skill_zip()).meta["format"] == FORMAT
    assert read_zip(skill_zip(format=1)).meta["format"] == FORMAT


def test_a_package_of_a_newer_format_is_refused_not_guessed() -> None:
    with pytest.raises(PackageError) as err:
        read_zip(skill_zip(format=FORMAT + 1))
    assert err.value.code == "newer_format"


def test_a_package_holds_up_to_four_hundred_files() -> None:
    """La biblioteca di «Come sto» è una skill con ~300 pagine: il tetto è 400 file."""
    import json as _json

    from jenny.store.package import MAX_FILES, PackageError, read_zip
    from tests.store.support import SKILL_MD, meta, zip_of

    def skill(pages: int) -> bytes:
        files: dict = {"package.json": _json.dumps(meta("skill")), "payload/SKILL.md": SKILL_MD}
        files.update({f"payload/references/library/p{i}.md": "# p\n" for i in range(pages)})
        return zip_of(files)

    assert MAX_FILES == 400
    assert len(read_zip(skill(MAX_FILES - 1)).payload) == MAX_FILES
    with pytest.raises(PackageError):
        read_zip(skill(MAX_FILES))


@pytest.mark.parametrize("extra", [{"private": "yes"}, {"private": 1}])
def test_private_is_a_boolean(extra) -> None:
    import json as _json

    from jenny.store.package import PackageError, read_zip
    from tests.store.support import SKILL_MD, meta, zip_of

    with pytest.raises(PackageError):
        read_zip(zip_of({"package.json": _json.dumps(meta("skill", **extra)),
                         "payload/SKILL.md": SKILL_MD}))


def test_private_is_for_a_piece_that_opens_a_notebook() -> None:
    """Un'app che conduce apre il suo quaderno come faceva un flusso: può nascere privato.
    Una skill non apre niente."""
    import json as _json

    from jenny.store.package import PackageError, read_zip
    from tests.store.support import SKILL_MD, meta, zip_of

    with pytest.raises(PackageError):
        read_zip(zip_of({"package.json": _json.dumps(meta("skill", private=True)),
                         "payload/SKILL.md": SKILL_MD}))
    app = {"format": 3, "name": "Diary", "description": "A diary.", "lives": "notebook",
           "conducts": True, "says": {"hello": "Greet the user."},
           "functions": {"start": {"description": "Placed.", "on": ["start"]}, "go_to": {"description": "The user picks a stage from the notebook.", "params": {"phase": {"type": "string"}, "copy": {"type": "string"}}, "required": ["phase"]},}}
    package = read_zip(zip_of({
        "package.json": _json.dumps(meta("app", private=True)),
        "payload/app.json": _json.dumps(app),
        "payload/run.py": "def start(ctx):\n    return {\"say\": \"hello\"}\n"
                          "def go_to(ctx, phase, copy=None):\n    return {}\n"}))
    assert package.meta["private"] is True and package.ready_notebook
