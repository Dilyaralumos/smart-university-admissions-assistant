"""python -m scripts.update_knowledge_base [--crawl-only | --index-only]."""
import argparse
import fcntl
import json
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from config import Config
from services.document_parser import download_url, extract_document, folder_links, source_kind
from services.knowledge_base import atomic_json, publish
from services.sdu_parser import ADMISSION_URL, Fetcher, canonical_url, parse_html


def crawl(directory, max_sources=80):
    fetcher = Fetcher()
    html, _, _ = fetcher.get(ADMISSION_URL)
    documents, links = parse_html(html, ADMISSION_URL)
    if len(documents) < 5:
        raise RuntimeError("Admission page structure changed: too few sections; existing index preserved")
    directory = Path(directory)
    additional = directory.parent / "additional_sources.json"
    if additional.exists():
        links.extend(json.loads(additional.read_text(encoding="utf-8")))
    raw = directory / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    (raw / "admission.html").write_bytes(html)
    queue, seen, issues = deque((link, 1) for link in links), {ADMISSION_URL}, []
    # Only follow the root's relevant links and public Drive-folder children.
    while queue and len(seen) <= max_sources:
        link, depth = queue.popleft()
        url = canonical_url(link["url"])
        if url in seen:
            continue
        seen.add(url)
        kind = source_kind(url)
        if kind == "form":
            issues.append({"url": url, "status": "form_link", "detail": "Registration form; not knowledge"})
            continue
        if kind == "web" and urlsplit(url).hostname not in {"sdu.edu.kz", "www.sdu.edu.kz"}:
            continue
        print(f"Reading {len(seen) - 1}: {link['title'][:70] or url}", flush=True)
        try:
            data, content_type, _ = fetcher.get(download_url(url))
            if kind == "folder":
                children = folder_links(data)
                if not children:
                    issues.append({"url": url, "status": "folder_unreadable", "detail": "No public file links found; add links in data/additional_sources.json"})
                queue.extend((child, depth + 1) for child in children if depth < 3)
                continue
            if kind == "web" and "html" in content_type:
                docs, _ = parse_html(data, url)
                found_issues = []
            else:
                docs, found_issues = extract_document(data, content_type, url, link["title"] or "Документ SDU")
            if docs:
                (raw / (docs[0]["id"] + ".source")).write_bytes(data)
            else:
                issues.append({"url": url, "status": "empty", "detail": "No readable content extracted"})
            documents.extend(docs)
            issues.extend(found_issues)
        except Exception as exc:
            # No response bodies or credentials in logs.
            issues.append({"url": url, "status": "unavailable", "detail": type(exc).__name__})
            print(f"  Unavailable ({type(exc).__name__}); recorded in report.", flush=True)
    if queue:
        issues.append({"status": "source_limit", "detail": f"Stopped at {max_sources} linked sources"})
    corpus = {"created_at": datetime.now(timezone.utc).isoformat(),
              "documents": list({d["id"]: d for d in documents}.values()), "issues": issues}
    atomic_json(directory / "corpus.json", corpus)
    atomic_json(directory / "crawl-report.json", {"sources_checked": len(seen), "documents": len(corpus["documents"]), "issues": issues})
    return corpus


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--crawl-only", action="store_true")
    modes.add_argument("--index-only", action="store_true")
    parser.add_argument("--max-sources", type=int, default=80)
    parser.add_argument("--ocr", action="store_true", help="Recognize scanned pages with OpenAI (billable; cached)")
    args = parser.parse_args()
    directory = Config.KNOWLEDGE_DIR
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / ".update.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            parser.exit(1, "Another knowledge update is running.\n")
        if args.index_only:
            corpus = json.loads((directory / "corpus.json").read_text())
        else:
            corpus = crawl(directory, args.max_sources)
        if args.ocr:
            from services.ocr import recover_scans
            corpus = recover_scans(corpus, directory, Config.OPENAI_API_KEY)
        print(f"Prepared {len(corpus['documents'])} text sections; {len(corpus['issues'])} report entries.", flush=True)
        if not args.crawl_only:
            active = publish(corpus, directory, Config.OPENAI_API_KEY)
            print(f"Published {len(active['documents'])} sections. Chat is ready.", flush=True)


if __name__ == "__main__":
    main()
