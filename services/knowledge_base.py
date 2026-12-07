"""Build a replacement index, then atomically publish its source manifest."""
import json
import os
import tempfile
import hashlib
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from openai import OpenAI
from services.checklists import build_checklist


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
            temporary = f.name
            json.dump(value, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary, path)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)


def load_active(directory):
    path = Path(directory) / "active.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def publish(corpus, directory, api_key):
    if not api_key:
        raise ValueError("Set OPENAI_API_KEY in .env before indexing")
    if not corpus["documents"]:
        raise ValueError("Cannot publish an empty knowledge base")
    previous = load_active(directory)
    failed_urls = {i.get("url") for i in corpus.get("issues", []) if i["status"] in {"unavailable", "needs_ocr", "empty", "ocr_failed"}}
    present_urls = {d["url"] for d in corpus["documents"]}
    if previous and ({d["url"] for d in previous["documents"]} & failed_urls) - present_urls:
        raise RuntimeError("Previously indexed sources could not be read. Existing index preserved; retry with --ocr or inspect crawl-report.json")
    old_files = {d["id"]: d for d in (previous or {}).get("documents", [])}
    client = OpenAI(api_key=api_key, timeout=45, max_retries=1)
    uploaded = []
    store = None
    # Admission sections stay separate, so a checklist keeps all its rows.
    # Group other pages by source to avoid hundreds of small hosted files.
    grouped = defaultdict(list)
    for doc in corpus["documents"]:
        group = doc["id"] if doc["url"] == "https://sdu.edu.kz/ru/admission/" else doc["url"]
        grouped[group].append(doc)
    packed = []
    for group, sections in grouped.items():
        url = sections[0]["url"]
        text = "\n\n".join(f"## {d['title']}\n{d['text']}" for d in sections)
        packed.append({"id": hashlib.sha256(group.encode()).hexdigest()[:24], "url": url,
                       "title": sections[0]["title"] if len(sections) == 1 else sections[0]["title"].split(" — ")[0], "text": text,
                       "academic_years": sorted({y for d in sections for y in d["academic_years"]}),
                       "fetched_at": max(d["fetched_at"] for d in sections),
                       "sha256": hashlib.sha256(text.encode()).hexdigest()})

    def upload(doc):
        old = old_files.get(doc["id"])
        if old and old["sha256"] == doc["sha256"]:
            return {**doc, "file_id": old["file_id"]}
        years = ", ".join(doc["academic_years"]) or "Не установлен; дата скачивания не подтверждает актуальность"
        text = (f"# {doc['title']}\nИсточник: {doc['url']}\n"
                f"Учебный год в тексте: {years}\nПроверено: {doc['fetched_at']}\n\n{doc['text']}")
        f = client.files.create(file=(f"sdu-{doc['id']}.md", text.encode("utf-8")), purpose="assistants")
        uploaded.append(f.id)
        return {**doc, "file_id": f.id}

    try:
        with ThreadPoolExecutor(max_workers=3) as pool:
            documents = list(pool.map(upload, packed))
        store = client.vector_stores.create(name="SDU admission knowledge", metadata={"application": "sdu-admissions"})
        batch = client.vector_stores.file_batches.create_and_poll(
            vector_store_id=store.id, file_ids=list(dict.fromkeys(d["file_id"] for d in documents)),
            chunking_strategy={"type": "static", "static": {"max_chunk_size_tokens": 4096, "chunk_overlap_tokens": 256}},
            poll_interval_ms=1500,
        )
        if batch.status != "completed" or batch.file_counts.failed:
            raise RuntimeError("OpenAI did not finish indexing all documents")
        manifest = {
            "vector_store_id": store.id,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "documents": [{k: v for k, v in d.items() if k != "text"} for d in documents],
            "issues": corpus.get("issues", []),
            "admission_checklist": build_checklist(corpus["documents"]),
        }
        atomic_json(Path(directory) / "active.json", manifest)
    except Exception:
        if store:
            try:
                client.vector_stores.delete(store.id)
            except Exception:
                pass
        for file_id in uploaded:
            try:
                client.files.delete(file_id)
            except Exception:
                pass
        raise
    # In-flight chats can finish against the old store; retire it after a week.
    if previous and previous["vector_store_id"] != store.id:
        try:
            client.vector_stores.update(previous["vector_store_id"], expires_after={"anchor": "last_active_at", "days": 7})
        except Exception:
            manifest["issues"].append({"status": "cleanup_pending", "detail": "Old vector store expiry could not be set"})
            atomic_json(Path(directory) / "active.json", manifest)
    return manifest
