from typing import Any, Literal

from pydantic import BaseModel, Field


class SessionPatchRequest(BaseModel):
    deckName: str | None = None
    modelName: str | None = None
    fieldMapping: dict[str, Any] | None = None


class SourceEntryRequest(BaseModel):
    entryId: str


class CurrentPatchRequest(SourceEntryRequest):
    draft: dict[str, Any]


class LookupRequest(SourceEntryRequest):
    word: str | None = None
    headword: str | None = None
    preserveDraft: bool = False


class ImageCandidatesRequest(SourceEntryRequest):
    retry: bool = False


class ImageSearchRequest(SourceEntryRequest):
    provider: Literal["unsplash", "pixabay"]
    queryId: str | None = None


class ImageSelectRequest(SourceEntryRequest):
    candidateId: str | None = None


class CommitRequest(SourceEntryRequest):
    action: Literal["create", "update"]
    removeTags: list[str] = Field(default_factory=list)
    flag: int | None = None
    routingToken: str | None = None


class CustomCardRequest(SourceEntryRequest):
    deckName: str | None = None
    deckId: int | None = Field(default=None, gt=0)
    profile: str | None = None
    routingToken: str | None = None
    modelName: str
    fields: dict[str, str]


class RoutingSettingsRequest(BaseModel):
    profile: str
    revision: int = Field(ge=1)
    globalRules: dict[str, int]
    sourceRules: dict[str, dict[str, int | None]] = Field(default_factory=dict)


class RoutingResolveRequest(BaseModel):
    source: str | None = None
    modelName: str
    override: dict[str, Any] | None = None


class ReviewSnapshotRequest(BaseModel):
    kind: Literal["tag", "flag"]
    value: str | int
    deckName: str | None = None


class ReviewItemLookupRequest(BaseModel):
    word: str
    headword: str | None = None
    fieldMapping: dict[str, Any] = Field(default_factory=dict)


class ReviewItemExistingNoteRequest(BaseModel):
    noteId: int
    draft: dict[str, Any] | None = None
    fieldMapping: dict[str, Any] | None = None


class ReviewItemPreviewRequest(BaseModel):
    draft: dict[str, Any]
    deckName: str | None = None
    modelName: str | None = None
    fieldMapping: dict[str, Any] = Field(default_factory=dict)


class ReviewItemCommitRequest(BaseModel):
    noteId: int | None = None
    cardId: int | None = None
    draft: dict[str, Any]
    action: Literal["create", "update"]
    removeTags: list[str] = Field(default_factory=list)
    flag: int | None = None
    deckName: str | None = None
    modelName: str | None = None
    fieldMapping: dict[str, Any] = Field(default_factory=dict)
    routingToken: str | None = None


class DeckContextRequest(BaseModel):
    deckName: str


class ModelSchemaRequest(BaseModel):
    modelName: str


class GeminiRequest(BaseModel):
    word: str
    dikiTranslations: list[list[str]] = Field(default_factory=list)


class GeminiReviewRequest(BaseModel):
    word: str
    currentTranslation: str
    proposedTranslations: list[list[str]]
