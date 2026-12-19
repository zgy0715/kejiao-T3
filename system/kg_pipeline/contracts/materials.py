from typing import Annotated, Literal

from pydantic import Field, NonNegativeInt, PositiveInt, model_validator

from .base import Coverage, CoverageState, Hash, Model, Purpose, Record, Source, Text, ref


class Asset(Record):
    record_type: Literal["Asset"]
    asset_id: ref("asset")
    asset_kind: Literal["ppt", "sub", "video", "preview"]
    parent_asset_id: ref("asset") | None
    page_no: PositiveInt | None
    local_path: Text | None
    media_type: Text
    content_hash: Hash | None
    available: bool

    @model_validator(mode="after")
    def check_asset(self):
        if self.available and not (self.content_hash and self.local_path):
            raise ValueError("available files require a path and content hash")
        if self.asset_kind == "preview":
            if not self.page_no or not self.parent_asset_id or self.parent_asset_id == self.asset_id:
                raise ValueError("preview needs an original asset and page")
        elif self.parent_asset_id or self.page_no:
            raise ValueError("only previews have an original page")
        return self


class Span(Model):
    start: NonNegativeInt
    end: PositiveInt

    @model_validator(mode="after")
    def check_span(self):
        if self.start >= self.end:
            raise ValueError("empty or reversed character interval")
        return self


class TimeRef(Model):
    entry_id: Text
    start_ms: NonNegativeInt
    end_ms: PositiveInt

    @model_validator(mode="after")
    def check_time(self):
        if self.start_ms >= self.end_ms:
            raise ValueError("empty or reversed time interval")
        return self


class PageSpan(Span):
    page_no: PositiveInt


class SubtitleSpan(Span, TimeRef):
    pass


class PageExcerpt(PageSpan):
    original_text: str


class SubtitleExcerpt(SubtitleSpan):
    original_text: str


class PageRange(Model):
    asset_id: ref("asset")
    first: PositiveInt
    last: PositiveInt

    @model_validator(mode="after")
    def check_range(self):
        if self.first > self.last:
            raise ValueError("reversed page range")
        return self


class Interval(Model):
    start_ms: NonNegativeInt
    end_ms: PositiveInt

    @model_validator(mode="after")
    def check_interval(self):
        if self.start_ms >= self.end_ms:
            raise ValueError("empty or reversed interval")
        return self


class Segment(Interval):
    segment_id: ref("segment")
    asset_id: ref("asset")
    chapter_ids: list[ref("chapter")]


class Calibration(Interval):
    offset_ms: int
    verified: bool


class Checkpoint(Model):
    subtitle_ms: NonNegativeInt
    video_ms: NonNegativeInt
    error_ms: int


class LectureMap(Record):
    record_type: Literal["LectureMap"]
    lecture_id: ref("lecture")
    asset_ids: list[ref("asset")]
    segments: list[Segment]
    page_ranges: list[PageRange]
    basis: Text
    coverage_status: CoverageState
    video_asset_id: ref("asset") | None
    calibration_segments: list[Calibration]
    checkpoints: list[Checkpoint]

    @model_validator(mode="after")
    def check_lecture(self):
        if not self.video_asset_id and (self.calibration_segments or self.checkpoints):
            raise ValueError("video calibration requires a video")
        if any(item.asset_id not in self.asset_ids for item in self.segments + self.page_ranges):
            raise ValueError("segment or page range outside lecture assets")
        return self


class Exclusion(Model):
    asset_id: ref("asset")
    span: PageSpan | SubtitleSpan
    reason: Text


class Scope(Record):
    record_type: Literal["Scope"]
    scope_id: ref("scope")
    purpose: Purpose
    segment_ids: list[ref("segment")]
    page_ranges: list[PageRange]
    excluded_spans: list[Exclusion]
    coverage: Coverage
    basis: Text
    manifest_hash: Hash
    development_overlap: bool

    @model_validator(mode="after")
    def check_scope(self):
        if not self.segment_ids and not self.page_ranges:
            raise ValueError("scope needs at least one teaching segment or page range")
        if self.purpose == "experiment" and (
            self.coverage.ppt != "complete" or self.coverage.sub != "complete"
            or not self.page_ranges or not self.segment_ids
        ):
            raise ValueError("experiments require complete, paired sources")
        return self


class Chunk(Record):
    record_type: Literal["Chunk"]
    chunk_id: ref("chunk")
    asset_id: ref("asset")
    dataset_version: Text
    source_kind: Source
    text: Text
    source_spans: Annotated[list[PageExcerpt | SubtitleExcerpt], Field(min_length=1)]
    chapter_ids: list[ref("chapter")]

    @model_validator(mode="after")
    def check_excerpts(self):
        for span in self.source_spans:
            if isinstance(span, PageSpan) != (self.source_kind == "ppt"):
                raise ValueError("span does not match source_kind")
            if len(span.original_text) != span.end - span.start:
                raise ValueError("original_text length must match its code point interval")
        return self

    def original(self, span: PageSpan | SubtitleSpan) -> str:
        matches = []
        for excerpt in self.source_spans:
            if excerpt.start <= span.start < span.end <= excerpt.end:
                if isinstance(span, PageSpan) and isinstance(excerpt, PageSpan):
                    same = span.page_no == excerpt.page_no
                elif isinstance(span, SubtitleSpan) and isinstance(excerpt, SubtitleSpan):
                    same = position(span) == position(excerpt)
                else:
                    same = False
                if same:
                    matches.append(excerpt.original_text[span.start-excerpt.start:span.end-excerpt.start])
        if len(matches) != 1:
            raise ValueError("span is ambiguous or outside the referenced chunk")
        return matches[0]


def position(item: TimeRef):
    return item.entry_id, item.start_ms, item.end_ms


class Evidence(Record):
    record_type: Literal["Evidence"]
    evidence_id: ref("evidence")
    asset_id: ref("asset")
    chunk_id: ref("chunk")
    quote: str
    original_spans: list[PageSpan | SubtitleSpan]
    page_refs: list[PositiveInt]
    time_refs: list[TimeRef]
    locator_method: Literal["exact", "normalized", "fuzzy", "page_scope", "seg_scope"]
    score: Annotated[float, Field(ge=0, le=1)] | None
    locator_version: Text
    valid: bool
    invalid_reason: Text | None

    @model_validator(mode="after")
    def check_locator(self):
        if not self.valid:
            if not self.invalid_reason:
                raise ValueError("invalid evidence needs an invalid_reason")
            return self
        if self.invalid_reason or not self.quote.strip() or not self.original_spans:
            raise ValueError("valid evidence needs a nonempty quote and spans")
        if self.locator_method in ("page_scope", "seg_scope"):
            raise ValueError("scope anchors do not prove an original quote")
        if self.locator_method == "fuzzy" and (self.score is None or self.score < 0.70):
            raise ValueError("fuzzy evidence needs a score of at least 0.70")
        pages = {s.page_no for s in self.original_spans if isinstance(s, PageSpan)}
        times = {position(s) for s in self.original_spans if isinstance(s, SubtitleSpan)}
        if bool(pages) == bool(times) or pages != set(self.page_refs) or times != set(map(position, self.time_refs)):
            raise ValueError("page or subtitle references do not match original spans")
        return self
