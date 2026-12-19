"""Local, versioned preparation plan. Candidate mappings never imply verified coverage."""

from pathlib import Path
from typing import Annotated

from pydantic import Field, PositiveInt, model_validator

from ..contracts.base import Hash, Model, SLUG, Text

Slug = Annotated[str, Field(pattern=f"^{SLUG}$")]


class Term(Model):
    term: Text
    aliases: list[Text]
    variant: Text
    context: list[Text]
    block: list[Text]
    reason: Text


class Part(Model):
    first: PositiveInt
    last: PositiveInt | None = None
    chapter: Slug | None
    pages: list[list[str | int]]
    basis: Text
    trial: bool = False

    @model_validator(mode="after")
    def check_part(self):
        if self.last is not None and self.last < self.first:
            raise ValueError("reversed teaching range")
        if self.trial and (not self.chapter or not self.pages):
            raise ValueError("trial needs a chapter and page ranges")
        for page in self.pages:
            if (len(page) != 3 or not isinstance(page[0], str)
                    or type(page[1]) is not int or type(page[2]) is not int
                    or not 1 <= page[1] <= page[2]):
                raise ValueError("expected [slide filename, first page, last page]")
        return self


class Course(Model):
    slides: Text
    subtitles: Text
    decks: dict[Text, Slug] = Field(default_factory=dict)
    lectures: dict[Text, list[Part]] = Field(default_factory=dict)
    terms: list[Term] = Field(default_factory=list)
    notes: dict[Text, Text] = Field(default_factory=dict)


class Plan(Model):
    courses: dict[Slug, Course] = Field(min_length=1)
    hashes: dict[Text, Hash] = Field(default_factory=dict)
    glossary_version: Text = "1"

    def discover(self, root: Path):
        files = []
        for course, spec in sorted(self.courses.items()):
            for key, extensions, configured in [
                (spec.slides, {".pptx", ".ppt"}, spec.decks),
                (spec.subtitles, {".srt"}, spec.lectures),
            ]:
                directory = (root / key).resolve()
                if not directory.is_relative_to(root) or not directory.is_dir():
                    raise ValueError(f"missing or external input directory: {key}")
                found = sorted(p for p in directory.rglob("*") if p.is_file()
                               and p.suffix.lower() in extensions and not p.name.startswith("~$"))
                if not found or not set(configured) <= {p.name for p in found}:
                    raise ValueError(f"missing planned files in {key}")
                if len({p.name for p in found}) != len(found):
                    raise ValueError(f"ambiguous filenames in {key}")
                for path in found:
                    if not path.resolve().is_relative_to(root):
                        raise ValueError("input outside selected root")
                    files.append((course, path))
        if len({p.resolve() for _, p in files}) != len(files):
            raise ValueError("source file assigned more than once")
        return files
