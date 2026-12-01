"""Focused tests for account-aware adapter resolution in AI task processors.

Covers the A1 defect: processors previously resolved every file through the
legacy provider registry, ignoring ``provider_account_id`` and therefore
breaking managed-storage-account isolation.

All databases are isolated in-memory SQLite instances; storage adapters and the
execution service are fakes, so no real files, credentials or providers are
touched.
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.ai.interfaces import ImageDescriptionResult
from backend.ai.processors import (
    IMAGE_DESCRIPTION_TASK_TYPE,
    TEXT_CLASSIFICATION_TASK_TYPE,
    ImageDescriptionProcessor,
    TextClassificationProcessor,
)
from backend.database import Base
from backend.models import AiTask, StorageAccount, UnifiedFileRecord
from backend.storage.account_adapter_manager import AccountAdapterManager
from backend.storage.account_manager import AccountStatus
from backend.storage.file_account_resolution import (
    StorageAccountNotConnectedError,
    StorageAccountNotFoundError,
    StorageAccountProviderMismatchError,
)
from backend.storage.interfaces import StorageOperations


# ---------------------------------------------------------------------------
# Doubles
# ---------------------------------------------------------------------------


class RecordingAdapter(StorageOperations):
    """Storage adapter that records downloads and forbids every other operation."""

    def __init__(self, content=b"hello world\n"):
        self.content = content
        self.downloads = []

    def download(self, provider_file_id):
        self.downloads.append(provider_file_id)
        return self.content

    def upload(self, file_data, name, logical_path):  # pragma: no cover - forbidden
        raise AssertionError("processor must not upload")

    def rename(self, provider_file_id, new_name):  # pragma: no cover - forbidden
        raise AssertionError("processor must not rename")

    def move(self, source_provider_file_id, target_logical_path):  # pragma: no cover
        raise AssertionError("processor must not move")

    def quarantine(self, provider_file_id):  # pragma: no cover - forbidden
        raise AssertionError("processor must not quarantine")

    def restore(self, quarantine_id):  # pragma: no cover - forbidden
        raise AssertionError("processor must not restore")

    def cleanup(self, quarantine_id):  # pragma: no cover - forbidden
        raise AssertionError("processor must not cleanup")


class FakeTextExecution:
    def __init__(self):
        self.texts = []

    def classify_text(self, text):
        self.texts.append(text)
        return {"document": 1.0}


class FakeImageExecution:
    def __init__(self):
        self.calls = []

    def describe_image(self, image, mime_type=None, **kwargs):
        self.calls.append((image, mime_type))
        return ImageDescriptionResult(
            description="A scanned receipt.",
            tags=("receipt",),
            model="fake-vision",
        )


def _forbidden_lookup():
    """Legacy registry double that fails when a managed record reaches it."""

    calls = []

    def lookup(provider):
        calls.append(provider)
        raise AssertionError(
            "legacy provider registry must not be used for a managed record"
        )

    lookup.calls = calls
    return lookup


def _recording_lookup(adapter):
    calls = []

    def lookup(provider):
        calls.append(provider)
        return adapter, None

    lookup.calls = calls
    return lookup


# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------


@pytest.fixture
def Session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    try:
        yield TestSession
    finally:
        engine.dispose()


def _create_account(Session, provider_id, *, status=AccountStatus.CONNECTED):
    db = Session()
    try:
        account = StorageAccount(
            provider_id=provider_id,
            display_name=f"{provider_id}-account",
            configuration={},
            status=status,
        )
        db.add(account)
        db.commit()
        return account.id
    finally:
        db.close()


def _seed_task(
    Session,
    *,
    task_type=TEXT_CLASSIFICATION_TASK_TYPE,
    provider="LOCAL",
    account_id=None,
    provider_file_id="provider-1",
    name="notes.txt",
    mime_type="text/plain",
    size_bytes=12,
):
    db = Session()
    try:
        record = UnifiedFileRecord(
            provider=provider,
            provider_account_id=account_id,
            provider_file_id=provider_file_id,
            name=name,
            logical_path=f"/{name}",
            mime_type=mime_type,
            size_bytes=size_bytes,
        )
        db.add(record)
        db.flush()

        task = AiTask(task_type=task_type, status="PROCESSING", file_id=record.id)
        db.add(task)
        db.commit()
        return task.id, record.id
    finally:
        db.close()


def _manager(Session, adapters=None):
    manager = AccountAdapterManager(Session)
    for account_id, adapter in (adapters or {}).items():
        manager.install(account_id, adapter)
    return manager


def _text_processor(Session, manager, lookup, execution=None):
    return TextClassificationProcessor(
        Session,
        execution if execution is not None else FakeTextExecution(),
        storage_lookup=lookup,
        account_adapter_manager=manager,
    )


def _image_processor(Session, manager, lookup, execution=None):
    return ImageDescriptionProcessor(
        Session,
        execution if execution is not None else FakeImageExecution(),
        storage_lookup=lookup,
        account_adapter_manager=manager,
    )


# ---------------------------------------------------------------------------
# 1. Legacy behaviour is preserved
# ---------------------------------------------------------------------------


def test_legacy_record_still_uses_provider_registry(Session):
    task_id, record_id = _seed_task(Session, account_id=None)
    adapter = RecordingAdapter()
    lookup = _recording_lookup(adapter)

    proposal = _text_processor(Session, _manager(Session), lookup)(task_id)

    assert lookup.calls == ["LOCAL"]
    assert adapter.downloads == ["provider-1"]
    assert proposal["file"] == {
        "id": record_id,
        "provider": "LOCAL",
        "provider_file_id": "provider-1",
        "name": "notes.txt",
        "mime_type": "text/plain",
        "size_bytes": 12,
    }


# ---------------------------------------------------------------------------
# 2 and 3. Managed accounts use exactly their own adapter
# ---------------------------------------------------------------------------


def test_managed_local_account_uses_its_exact_adapter(Session):
    account_id = _create_account(Session, "LOCAL")
    task_id, _ = _seed_task(Session, account_id=account_id)
    adapter = RecordingAdapter()
    lookup = _forbidden_lookup()

    _text_processor(Session, _manager(Session, {account_id: adapter}), lookup)(
        task_id
    )

    assert adapter.downloads == ["provider-1"]
    assert lookup.calls == []


def test_managed_google_drive_account_uses_its_exact_adapter(Session):
    account_id = _create_account(Session, "GOOGLE_DRIVE")
    task_id, _ = _seed_task(
        Session,
        provider="GOOGLE_DRIVE",
        account_id=account_id,
        provider_file_id="drive-file-1",
    )
    adapter = RecordingAdapter()
    lookup = _forbidden_lookup()

    _text_processor(Session, _manager(Session, {account_id: adapter}), lookup)(
        task_id
    )

    assert adapter.downloads == ["drive-file-1"]
    assert lookup.calls == []


# ---------------------------------------------------------------------------
# 4. Accounts of the same provider never cross over
# ---------------------------------------------------------------------------


def test_same_provider_accounts_never_cross_over(Session):
    first_id = _create_account(Session, "LOCAL")
    second_id = _create_account(Session, "LOCAL")
    first_adapter = RecordingAdapter()
    second_adapter = RecordingAdapter()
    manager = _manager(
        Session, {first_id: first_adapter, second_id: second_adapter}
    )
    lookup = _forbidden_lookup()
    processor = _text_processor(Session, manager, lookup)

    first_task, _ = _seed_task(
        Session, account_id=first_id, provider_file_id="first-file"
    )
    second_task, _ = _seed_task(
        Session, account_id=second_id, provider_file_id="second-file"
    )

    processor(first_task)
    assert first_adapter.downloads == ["first-file"]
    assert second_adapter.downloads == []

    processor(second_task)
    assert first_adapter.downloads == ["first-file"]
    assert second_adapter.downloads == ["second-file"]
    assert lookup.calls == []


# ---------------------------------------------------------------------------
# 5, 6 and 7. Managed failures are safe and never fall back
# ---------------------------------------------------------------------------


def test_missing_managed_account_fails_safely(Session):
    task_id, _ = _seed_task(Session, account_id="account-does-not-exist")
    lookup = _forbidden_lookup()

    with pytest.raises(StorageAccountNotFoundError):
        _text_processor(Session, _manager(Session), lookup)(task_id)

    assert lookup.calls == []


def test_provider_account_mismatch_fails_safely(Session):
    drive_account_id = _create_account(Session, "GOOGLE_DRIVE")
    task_id, _ = _seed_task(
        Session, provider="LOCAL", account_id=drive_account_id
    )
    adapter = RecordingAdapter()
    lookup = _forbidden_lookup()

    with pytest.raises(StorageAccountProviderMismatchError):
        _text_processor(
            Session, _manager(Session, {drive_account_id: adapter}), lookup
        )(task_id)

    assert adapter.downloads == []
    assert lookup.calls == []


def test_failed_managed_resolution_never_falls_back_to_registry(Session):
    account_id = _create_account(
        Session, "LOCAL", status=AccountStatus.DISCONNECTED
    )
    task_id, _ = _seed_task(Session, account_id=account_id)
    legacy_adapter = RecordingAdapter()
    lookup = _recording_lookup(legacy_adapter)

    with pytest.raises(StorageAccountNotConnectedError):
        _text_processor(Session, _manager(Session), lookup)(task_id)

    assert legacy_adapter.downloads == []
    assert lookup.calls == []


# ---------------------------------------------------------------------------
# Both processors share the account-aware resolver
# ---------------------------------------------------------------------------


def test_image_description_processor_uses_managed_account_adapter(Session):
    account_id = _create_account(Session, "GOOGLE_DRIVE")
    task_id, _ = _seed_task(
        Session,
        task_type=IMAGE_DESCRIPTION_TASK_TYPE,
        provider="GOOGLE_DRIVE",
        account_id=account_id,
        provider_file_id="drive-image-1",
        name="scan.png",
        mime_type="image/png",
        size_bytes=len(b"image bytes"),
    )
    adapter = RecordingAdapter(content=b"image bytes")
    execution = FakeImageExecution()
    lookup = _forbidden_lookup()

    proposal = _image_processor(
        Session, _manager(Session, {account_id: adapter}), lookup, execution
    )(task_id)

    assert adapter.downloads == ["drive-image-1"]
    assert execution.calls == [(b"image bytes", "image/png")]
    assert proposal["image_understanding"]["description"] == "A scanned receipt."
    assert lookup.calls == []
