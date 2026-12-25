#!/usr/bin/env python3
import argparse
import hashlib
import json
import os
import re
import shutil
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "pdfs.json"


def slug(value: str) -> str:
    value = re.sub(r"[^a-zA-Z0-9]+", "-", value.strip()).strip("-").lower()
    return value or "document"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_catalog() -> list:
    if not CATALOG.exists():
        return []
    data = json.loads(CATALOG.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError("pdfs.json must contain a JSON array")
    return data


def save_catalog(entries: list) -> None:
    entries.sort(key=lambda item: (str(item.get("course", "")).lower(),
                                   str(item.get("category", "")).lower(),
                                   str(item.get("title", "")).lower()))
    CATALOG.write_text(json.dumps(entries, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def catalog_source_key(entry: dict) -> str:
    return str(entry.get("source_key") or entry.get("source_repo", "")).strip("/")


def validate_release_url(url: str, source_repo: str) -> None:
    parsed = urlparse(url)
    if (parsed.scheme != "https" or parsed.netloc != "github.com"
            or parsed.query or parsed.fragment
            or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", source_repo)):
        raise ValueError("release_url must be a HTTPS GitHub URL")
    parts = [unquote(part) for part in parsed.path.split("/") if part]
    expected = source_repo.strip("/")
    if len(parts) != 6 or "/".join(parts[:2]) != expected or parts[2:4] != ["releases", "download"]:
        raise ValueError("release_url must point to a GitHub release asset in source_repo")


def relative_web_path(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def catalog_pdf_path(file_path: str) -> Path:
    relative = Path(file_path)
    if relative.is_absolute() or ".." in relative.parts or relative.suffix.lower() != ".pdf":
        raise ValueError(f"catalog file_path must be a relative PDF path: {file_path}")
    candidate = ROOT / relative
    current = ROOT
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError(f"catalog PDF path cannot contain symlinks: {file_path}")
    resolved = candidate.resolve()
    if ROOT.resolve() not in resolved.parents:
        raise ValueError(f"catalog PDF path must stay inside the repository: {file_path}")
    return resolved


def save_pdf_response(response, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination_tmp = destination.with_suffix(destination.suffix + ".tmp")
    try:
        content_type = response.headers.get_content_type()
        if content_type not in ("application/pdf", "application/octet-stream", "binary/octet-stream"):
            raise ValueError(f"download returned unsupported content type: {content_type}")
        with destination_tmp.open("wb") as output:
            for chunk in iter(lambda: response.read(1024 * 1024), b""):
                output.write(chunk)
        if destination_tmp.stat().st_size == 0:
            raise ValueError("downloaded PDF is empty")
        with destination_tmp.open("rb") as downloaded:
            if downloaded.read(5) != b"%PDF-":
                raise ValueError("downloaded asset is not a PDF")
        destination_tmp.replace(destination)
    finally:
        if destination_tmp.exists():
            destination_tmp.unlink()


class NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


def github_api_request(url: str, token: str, accept: str):
    request = Request(url, headers={
        "Accept": accept,
        "Authorization": f"Bearer {token}",
        "User-Agent": "pdf-hub",
        "X-GitHub-Api-Version": "2022-11-28",
    })
    return urlopen(request, timeout=30)


def download_private_asset(url: str, source_repo: str, destination: Path, token: str) -> None:
    parsed = urlparse(url)
    parts = [unquote(part) for part in parsed.path.split("/") if part]
    if len(parts) != 6 or parts[2:4] != ["releases", "download"]:
        raise ValueError("release_url must identify one release asset")
    tag, asset_name = parts[4], parts[5]
    api_root = f"https://api.github.com/repos/{source_repo}"
    try:
        with github_api_request(
            f"{api_root}/releases/tags/{quote(tag, safe='')}",
            token,
            "application/vnd.github+json",
        ) as response:
            release = json.load(response)
        asset = next((item for item in release.get("assets", []) if item.get("name") == asset_name), None)
        if not asset or urlparse(asset.get("browser_download_url", "")).path != parsed.path:
            raise ValueError(f"release asset not found or URL mismatch: {asset_name}")
        asset_request_url = f"{api_root}/releases/assets/{asset['id']}"
        opener = build_opener(NoRedirectHandler())
        request = Request(asset_request_url, headers={
            "Accept": "application/octet-stream",
            "Authorization": f"Bearer {token}",
            "User-Agent": "pdf-hub",
            "X-GitHub-Api-Version": "2022-11-28",
        })
        try:
            response = opener.open(request, timeout=30)
        except HTTPError as error:
            location = error.headers.get("Location", "")
            redirected = urlparse(location)
            if error.code not in (301, 302, 303, 307, 308) or redirected.scheme != "https" or redirected.hostname not in (
                "release-assets.githubusercontent.com", "objects.githubusercontent.com"
            ):
                raise
            response = urlopen(Request(location, headers={"User-Agent": "pdf-hub"}), timeout=30)
        with response:
            save_pdf_response(response, destination)
    except HTTPError as error:
        raise ValueError(f"private GitHub release download failed with HTTP {error.code}") from error
    except URLError as error:
        raise ValueError(f"private GitHub release download failed: {error.reason}") from error


def download_asset(url: str, source_repo: str, destination: Path) -> None:
    token = os.environ.get("SOURCE_REPO_READ_TOKEN")
    if token:
        download_private_asset(url, source_repo, destination, token)
    else:
        with urlopen(url, timeout=30) as response:
            save_pdf_response(response, destination)


def update_from_dispatch(payload: dict) -> None:
    documents = payload.get("documents") if "documents" in payload else [payload]
    replace_source = payload.get("replace_source", False)
    if not isinstance(replace_source, bool):
        raise ValueError("replace_source must be a boolean")
    source_repo = str(payload.get("source_repo", "")).strip("/")
    source_key = str(payload.get("source_key") or source_repo).strip("/")
    repository_pattern = r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+"
    if replace_source and not re.fullmatch(repository_pattern, source_repo):
        raise ValueError("replace_source needs a valid source_repo")
    if replace_source and not re.fullmatch(repository_pattern, source_key):
        raise ValueError("replace_source needs a valid source_key")
    if not isinstance(documents, list) or (not documents and not replace_source):
        raise ValueError("dispatch documents must be a non-empty array unless replacing a source snapshot")

    entries = load_catalog()
    updated_ids = set()
    for document in documents:
        if not isinstance(document, dict):
            raise ValueError("each dispatch document must be an object")
        if replace_source and str(document.get("source_repo", "")).strip("/") != source_repo:
            raise ValueError("all replacement documents must belong to source_repo")
        document_source_key = str(document.get("source_key") or source_key).strip("/")
        if replace_source and document_source_key != source_key:
            raise ValueError("all replacement documents must belong to source_key")
        entry = catalog_entry_from_dispatch(document, source_key)
        if entry["id"] in updated_ids:
            raise ValueError(f"duplicate dispatch id: {entry['id']}")
        updated_ids.add(entry["id"])
        entries = [
            item for item in entries
            if item.get("id") != entry["id"] or catalog_source_key(item) != source_key
        ]
        entries.append(entry)
    if replace_source:
        entries = [
            item for item in entries
            if catalog_source_key(item) != source_key or item.get("id") in updated_ids
        ]
    save_catalog(entries)


def catalog_entry_from_dispatch(payload: dict, source_key: str | None = None) -> dict:
    required = ("id", "title", "course", "category", "source_repo")
    missing = [key for key in required if not str(payload.get(key, "")).strip()]
    if missing:
        raise ValueError("missing dispatch fields: " + ", ".join(missing))

    entry_id = slug(str(payload["id"]))
    release_url = str(payload.get("release_url") or payload.get("download_url") or "").strip()
    source_repo = str(payload["source_repo"]).strip("/")
    source_key = str(source_key or payload.get("source_key") or source_repo).strip("/")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", source_key):
        raise ValueError("source_key must be a valid owner/repository")
    updated_at = str(payload.get("updated_at") or payload.get("tag") or "").strip()
    sha = str(payload.get("sha") or "").strip().lower()

    if release_url:
        validate_release_url(release_url, source_repo)
        destination = ROOT / "published-pdfs" / slug(str(payload["course"])) / f"{entry_id}.pdf"
        download_asset(release_url, source_repo, destination)
        sha = sha256(destination)
        expected_sha = str(payload.get("sha") or "").strip().lower()
        if expected_sha and (not re.fullmatch(r"[a-f0-9]{64}", expected_sha) or sha != expected_sha):
            raise ValueError(f"downloaded PDF SHA mismatch for catalog entry {entry_id}")
    else:
        file_path = str(payload.get("file_path") or "").strip()
        if not file_path:
            raise ValueError("dispatch payload needs release_url/download_url or file_path")
        source = (ROOT / file_path).resolve()
        if ROOT.resolve() not in source.parents or source.suffix.lower() != ".pdf" or not source.is_file():
            raise ValueError("file_path must point to an existing PDF inside the repository")
        destination = source
        sha = sha256(destination)

    entry = {
        "id": entry_id,
        "title": str(payload["title"]).strip(),
        "course": str(payload["course"]).strip(),
        "category": str(payload["category"]).strip(),
        "source_repo": source_repo,
        "source_key": source_key,
        "file_path": relative_web_path(destination),
        "release_url": release_url or None,
        "sha": sha,
        "updated_at": updated_at,
    }
    return entry


def download_catalog_assets() -> None:
    entries = load_catalog()
    changed = False
    for entry in entries:
        release_url = str(entry.get("release_url") or "").strip()
        if not release_url:
            continue
        source_repo = str(entry.get("source_repo") or "").strip("/")
        validate_release_url(release_url, source_repo)
        destination = catalog_pdf_path(str(entry.get("file_path", "")))
        expected_sha = str(entry.get("sha") or "").strip().lower()
        if destination.is_file() and expected_sha and sha256(destination) == expected_sha:
            continue
        download_asset(release_url, source_repo, destination)
        actual_sha = sha256(destination)
        if expected_sha and (not re.fullmatch(r"[a-f0-9]{64}", expected_sha) or actual_sha != expected_sha):
            raise ValueError(f"downloaded PDF SHA mismatch for catalog entry {entry.get('id', '<unknown>')}")
        if actual_sha != expected_sha:
            entry["sha"] = actual_sha
            changed = True
    if changed:
        save_catalog(entries)


def sync_manual_pdfs() -> None:
    entries = load_catalog()
    known_ids = {item.get("id") for item in entries if item.get("id")}
    pdf_root = ROOT / "pdfs"
    if not pdf_root.exists():
        return

    for pdf in sorted(pdf_root.rglob("*.pdf")):
        rel = pdf.relative_to(pdf_root)
        entry_id = slug(pdf.stem)
        if len(rel.parts) > 1:
            entry_id = slug(rel.parts[0]) + "-" + entry_id
        if entry_id in known_ids:
            continue
        course = rel.parts[0].replace("-", " ").title() if len(rel.parts) > 1 else "Sonstige"
        entries.append({
            "id": entry_id,
            "title": re.sub(r"[-_]+", " ", pdf.stem).strip().title(),
            "course": course,
            "category": "Sonstige",
            "source_repo": "",
            "file_path": relative_web_path(pdf),
            "release_url": None,
            "sha": sha256(pdf),
            "updated_at": "",
        })
    save_catalog(entries)


def verify_catalog() -> None:
    entries = load_catalog()
    seen = set()
    for entry in entries:
        for key in ("id", "title", "course", "category", "file_path", "sha"):
            if not str(entry.get(key, "")).strip():
                raise ValueError(f"catalog entry {entry.get('id', '<unknown>')} is missing {key}")
        if entry["id"] in seen:
            raise ValueError(f"duplicate catalog id: {entry['id']}")
        seen.add(entry["id"])
        pdf = catalog_pdf_path(entry["file_path"])
        if not pdf.is_file():
            raise ValueError(f"missing PDF for catalog entry {entry['id']}: {entry['file_path']}")
        if sha256(pdf) != entry["sha"]:
            raise ValueError(f"SHA mismatch for catalog entry {entry['id']}")


def prepare_site(destination: Path) -> None:
    site_root = Path(destination)
    site_root.mkdir(parents=True, exist_ok=True)
    for entry in load_catalog():
        source = catalog_pdf_path(str(entry.get("file_path", "")))
        if not source.is_file():
            raise ValueError(f"missing PDF for catalog entry {entry.get('id', '<unknown>')}")
        relative = Path(entry["file_path"])
        target = site_root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dispatch-json", help="JSON object from repository_dispatch client_payload")
    parser.add_argument("--sync-manual", action="store_true")
    parser.add_argument("--download-catalog", action="store_true")
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--prepare-site", type=Path)
    args = parser.parse_args()

    try:
        if args.dispatch_json:
            payload = json.loads(args.dispatch_json)
            if not isinstance(payload, dict):
                raise ValueError("--dispatch-json must contain a JSON object")
            update_from_dispatch(payload)
        if args.sync_manual:
            sync_manual_pdfs()
        if args.download_catalog:
            download_catalog_assets()
        if args.verify:
            verify_catalog()
        if args.prepare_site:
            prepare_site(args.prepare_site)
    except (json.JSONDecodeError, OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
