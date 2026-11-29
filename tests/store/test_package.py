"""Il pacchetto della bottega: cosa entra, e cosa lo fa rifiutare tutto."""

from __future__ import annotations

import json

import pytest

from jenny.store.package import (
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
    {"version": "latest"}, {"hosts": ["https://example.com"]},
    {"summary": {"en": "x" * 161}}, {"title": {"english": "x"}},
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


def test_writing_the_same_package_twice_gives_the_same_bytes() -> None:
    package = read_zip(app_zip())
    first = write_zip(package)
    assert write_zip(read_zip(first)) == first
    assert set(read_zip(first).payload) == {"app.json", "AGENT.md", "app/index.html"}
