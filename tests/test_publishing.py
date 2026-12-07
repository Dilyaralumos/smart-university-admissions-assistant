import json
from types import SimpleNamespace as NS

import pytest

from services.knowledge_base import publish


def test_failed_indexing_preserves_previous_manifest(tmp_path, monkeypatch):
    previous = {"vector_store_id": "vs-old", "documents": []}
    path = tmp_path / "active.json"
    path.write_text(json.dumps(previous))
    removed = []
    client = NS(files=NS(create=lambda **kwargs: NS(id="file-new"), delete=lambda item: removed.append(item)),
                vector_stores=NS(create=lambda **kwargs: NS(id="vs-new"), delete=lambda item: removed.append(item),
                    file_batches=NS(create_and_poll=lambda **kwargs: NS(status="failed", file_counts=NS(failed=1)))))
    monkeypatch.setattr("services.knowledge_base.OpenAI", lambda **kwargs: client)
    corpus = {"documents": [{"id": "d", "url": "https://sdu.edu.kz/ru/admission/", "title": "Admission",
                             "text": "Official text", "academic_years": [], "fetched_at": "2026-10-19", "sha256": "hash"}], "issues": []}
    with pytest.raises(RuntimeError):
        publish(corpus, tmp_path, "test-key")
    assert json.loads(path.read_text()) == previous
    assert set(removed) == {"vs-new", "file-new"}
