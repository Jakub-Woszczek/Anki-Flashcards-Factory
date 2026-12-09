import re
from contextlib import asynccontextmanager

from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from backend.existing_note_coverage import ExistingNoteCoverage
from backend.offline_coverage import OfflineCoverage
from backend.remote_health import check_remote_node
from backend.remote_preparation import RemotePreparation
from backend.routing import RoutingError
from backend.schemas import (
    CommitRequest,
    CurrentPatchRequest,
    CustomCardRequest,
    DeckContextRequest,
    GeminiRequest,
    GeminiReviewRequest,
    ImageCandidatesRequest,
    ImageSearchRequest,
    ImageSelectRequest,
    LookupRequest,
    ModelSchemaRequest,
    ReviewItemCommitRequest,
    ReviewItemExistingNoteRequest,
    ReviewItemLookupRequest,
    ReviewItemPreviewRequest,
    ReviewSnapshotRequest,
    RoutingResolveRequest,
    RoutingSettingsRequest,
    SessionPatchRequest,
    SourceEntryRequest,
)
from backend.services import FactoryService, ServiceError
from backend.settings import ROOT_DIR, load_environment
from external_apis.anki_connect import AnkiConnect
from external_apis.image_quota import QuotaStop
from external_apis.image_sources import ImageError

load_environment()
service = FactoryService()


@asynccontextmanager
async def lifespan(application: FastAPI):
    preparation = RemotePreparation.from_environment(service.diki.resources.root)
    service.remote_preparation = preparation
    note_coverage = ExistingNoteCoverage(
        service.diki.resources.root,
        AnkiConnect,
        service.notes,
        on_reconciled=preparation.notify if preparation is not None else None,
    )
    application.state.note_coverage = note_coverage
    local_coverage = OfflineCoverage(service.diki.resources.root)
    application.state.local_coverage = local_coverage
    try:
        note_coverage.start()
        local_coverage.start()
        if preparation is not None:
            preparation.start()
        yield
    finally:
        note_coverage.close()
        local_coverage.close()
        application.state.note_coverage = None
        application.state.local_coverage = None
        if preparation is not None:
            preparation.close()
        service.remote_preparation = None
        try:
            if not getattr(application.state, "shutdown_sync_flushed", False):
                service.flush_sync()
        finally:
            images = getattr(service, "images", None)
            if images is not None:
                images.close()
                service.images = None
            service.diki.resources.close()


app = FastAPI(title="Anki Flashcards Factory", docs_url=None, redoc_url=None, lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(ServiceError)
async def service_error_handler(_: Request, error: ServiceError):
    return JSONResponse(status_code=error.status_code, content={"detail": error.message})


@app.exception_handler(RoutingError)
async def routing_error_handler(_: Request, error: RoutingError):
    return JSONResponse(status_code=409, content={"detail": str(error)})


@app.get("/backend/routing")
def routing_settings():
    return service.routing_settings()


@app.get("/backend/verb-audio/{key}")
def verb_audio(key: str):
    if not re.fullmatch(r"[a-f0-9]{64}", key):
        raise HTTPException(404, "Recording not found")
    content = service.diki.resources._cached("@verb-audio:" + key, "audio")
    if content is None:
        raise HTTPException(404, "Recording is not cached")
    return Response(content, media_type="audio/mpeg")


@app.put("/backend/routing")
def save_routing(request: RoutingSettingsRequest):
    return service.save_routing(request)


@app.post("/backend/routing/resolve")
def resolve_routing(request: RoutingResolveRequest):
    return service.resolve_routing(request.source, request.modelName, request.override)


@app.get("/backend/status")
def status():
    return service.status()


@app.exception_handler(ImageError)
async def image_error_handler(_: Request, error: ImageError):
    return JSONResponse(status_code=400, content={"detail": str(error)})


@app.exception_handler(QuotaStop)
async def image_quota_handler(_: Request, error: QuotaStop):
    return JSONResponse(status_code=429, content={"detail": str(error)})


@app.post("/backend/sessions/{session_id}/current/images")
def current_images(session_id: str, request: ImageCandidatesRequest):
    return service.current_images(session_id, request.entryId, retry=request.retry)


@app.post("/backend/sessions/{session_id}/current/images/search")
def search_images(session_id: str, request: ImageSearchRequest):
    return service.search_images(session_id, request.entryId, request.provider, request.queryId)


@app.post("/backend/sessions/{session_id}/current/images/query")
def image_query(session_id: str, request: SourceEntryRequest):
    return service.image_query(session_id, request.entryId)


@app.post("/backend/sessions/{session_id}/current/images/select")
def select_image(session_id: str, request: ImageSelectRequest):
    return service.select_image(session_id, request.entryId, request.candidateId)


@app.get("/backend/images/assets/{name}")
def image_asset(name: str):
    resources = service.image_resources()
    path = resources.asset_path(name)
    resources.asset_bytes(name.split(".")[0])
    return FileResponse(path, media_type="image/png" if path.suffix == ".png" else "image/jpeg")


@app.get("/backend/anki/media")
def anki_media(filename: str):
    content, media_type = service.anki_media(filename)
    return Response(
        content,
        media_type=media_type,
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@app.get("/backend/remote-node/health")
def remote_node_health():
    return check_remote_node()


@app.get("/backend/offline-coverage")
def offline_coverage():
    local_coverage = getattr(app.state, "local_coverage", None)
    if local_coverage is None:
        raise HTTPException(status_code=503, detail="Local coverage worker is not running")
    result = local_coverage.status()
    note_coverage = getattr(app.state, "note_coverage", None)
    result["existingNotes"] = note_coverage.status() if note_coverage is not None else None
    preparation = getattr(service, "remote_preparation", None)
    result["remotePreparation"] = (
        preparation.status() if preparation is not None else {"enabled": False}
    )
    return result


@app.post("/backend/shutdown")
def shutdown_app(
    background_tasks: BackgroundTasks,
    x_anki_factory_shutdown: str | None = Header(default=None),
):
    # A non-simple header prevents another website from issuing this local shutdown request.
    if x_anki_factory_shutdown != "true":
        raise HTTPException(
            status_code=403, detail="Shutdown requests must come from the Factory UI"
        )
    result = service.flush_sync()
    app.state.shutdown_sync_flushed = True
    server = getattr(app.state, "uvicorn_server", None)
    if server is None:
        raise HTTPException(
            status_code=409, detail="This server cannot be stopped from the browser"
        )
    background_tasks.add_task(setattr, server, "should_exit", True)
    return result


@app.get("/backend/sessions")
def list_sessions():
    return service.list_sessions()


@app.get("/backend/sessions/{session_id}")
def get_session(session_id: str):
    return service.session(session_id)


@app.patch("/backend/sessions/{session_id}")
def patch_session(session_id: str, request: SessionPatchRequest):
    return service.update_session(
        session_id,
        deck_name=request.deckName,
        model_name=request.modelName,
        field_mapping=request.fieldMapping,
    )


@app.post("/backend/sessions/{session_id}/current/lookup")
def lookup_current(session_id: str, request: LookupRequest):
    return service.lookup_current(
        session_id,
        request.word,
        entry_id=request.entryId,
        headword=request.headword,
        preserve_draft=request.preserveDraft,
    )


@app.patch("/backend/sessions/{session_id}/current")
def patch_current(session_id: str, request: CurrentPatchRequest):
    return service.update_current_draft(session_id, request.draft, entry_id=request.entryId)


@app.post("/backend/sessions/{session_id}/current/preview")
def preview_current(session_id: str, request: SourceEntryRequest):
    return service.preview_current(session_id, entry_id=request.entryId)


@app.get("/backend/sessions/{session_id}/current/existing-note")
def existing_note(session_id: str):
    return service.existing_note(session_id)


@app.post("/backend/sessions/{session_id}/current/commit")
def commit_current(session_id: str, request: CommitRequest):
    return service.commit_current(
        session_id,
        request.action,
        request.removeTags,
        request.flag,
        entry_id=request.entryId,
        routing_token=request.routingToken,
    )


@app.post("/backend/sessions/{session_id}/current/discard")
def discard_current(session_id: str, request: SourceEntryRequest):
    return service.discard_current(session_id, entry_id=request.entryId)


@app.post("/backend/sessions/{session_id}/current/retry-removal")
def retry_source_removal(session_id: str, request: SourceEntryRequest):
    return service.retry_source_removal(session_id, entry_id=request.entryId)


@app.post("/backend/sessions/{session_id}/current/custom-card")
def create_custom_card(session_id: str, request: CustomCardRequest):
    return service.create_custom_card(
        session_id,
        request.deckName,
        request.modelName,
        request.fields,
        entry_id=request.entryId,
        deck_id=request.deckId,
        routing_profile=request.profile,
        routing_token=request.routingToken,
    )


@app.post("/backend/gemini/translate")
def gemini_translate(request: GeminiRequest):
    return service.gemini_translation(request.word, request.dikiTranslations)


@app.post("/backend/gemini/review-translations")
def gemini_review(request: GeminiReviewRequest):
    return service.gemini_review(
        request.word, request.currentTranslation, request.proposedTranslations
    )


@app.get("/backend/review/inventory")
def review_inventory(deckName: str | None = None):
    return service.review_inventory(deckName)


@app.post("/backend/review/snapshot")
def review_snapshot(request: ReviewSnapshotRequest):
    return service.review_snapshot(request.kind, request.value, request.deckName)


@app.post("/backend/review/item/lookup")
def review_item_lookup(request: ReviewItemLookupRequest):
    return service.review_item_lookup(request.word, request.fieldMapping, headword=request.headword)


@app.post("/backend/review/item/existing-note")
def review_item_existing_note(request: ReviewItemExistingNoteRequest):
    return service.review_item_existing_note(request.noteId, request.draft, request.fieldMapping)


@app.post("/backend/review/item/preview")
def review_item_preview(request: ReviewItemPreviewRequest):
    return service.review_item_preview(
        request.draft, request.deckName, request.modelName, request.fieldMapping
    )


@app.post("/backend/review/item/commit")
def review_item_commit(request: ReviewItemCommitRequest):
    return service.review_item_commit(
        request.noteId,
        request.cardId,
        request.draft,
        request.action,
        request.removeTags,
        request.flag,
        request.deckName,
        request.modelName,
        request.fieldMapping,
        request.routingToken,
    )


@app.get("/backend/decks")
def decks():
    return service.decks()


@app.get("/backend/deck-tree")
def deck_tree():
    return service.deck_tree()


@app.post("/backend/deck-context")
def deck_context(request: DeckContextRequest):
    return service.deck_context(request.deckName)


@app.get("/backend/models")
def models():
    return service.models()


@app.post("/backend/model-schema")
def model_schema(request: ModelSchemaRequest):
    return service.model_schema(request.modelName)


DIST_DIR = ROOT_DIR / "frontend" / "dist"
if DIST_DIR.exists():
    assets_dir = DIST_DIR / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def frontend(path: str):
        if path.startswith("backend/"):
            raise HTTPException(status_code=404, detail="Backend route was not found")
        candidate = DIST_DIR / path
        if path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(DIST_DIR / "index.html", headers={"Cache-Control": "no-store"})
