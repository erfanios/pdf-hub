import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATALOG_SCRIPT = ROOT / "scripts" / "catalog.py"


class CatalogTest(unittest.TestCase):
    def setUp(self):
        self.original = (ROOT / "pdfs.json").read_bytes()

    def tearDown(self):
        (ROOT / "pdfs.json").write_bytes(self.original)

    def test_manual_pdf_sync_and_verify(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temp:
            pdf = Path(temp) / "sample.pdf"
            pdf.write_bytes(b"%PDF-1.4 test")
            (ROOT / "pdfs").mkdir(exist_ok=True)
            destination = ROOT / "pdfs" / "testfach" / "sample.pdf"
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(pdf.read_bytes())
            try:
                subprocess.run([sys.executable, str(CATALOG_SCRIPT), "--sync-manual"], check=True)
                subprocess.run([sys.executable, str(CATALOG_SCRIPT), "--verify"], check=True)
                entries = json.loads((ROOT / "pdfs.json").read_text())
                entry = next(item for item in entries if item["id"] == "testfach-sample")
                self.assertEqual(entry["sha"], hashlib.sha256(destination.read_bytes()).hexdigest())
            finally:
                destination.unlink()

    def test_verify_rejects_missing_file(self):
        (ROOT / "pdfs.json").write_text(json.dumps([{
            "id": "missing", "title": "Missing", "course": "Test",
            "category": "Skript", "source_repo": "", "file_path": "pdfs/missing.pdf",
            "release_url": None, "sha": "0" * 64, "updated_at": ""
        }]))
        result = subprocess.run([sys.executable, str(CATALOG_SCRIPT), "--verify"], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("missing PDF", result.stderr)

    def test_batch_dispatch_updates_all_entries(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temp:
            first = Path(temp) / "first.pdf"
            second = Path(temp) / "second.pdf"
            first.write_bytes(b"%PDF-1.4 first")
            second.write_bytes(b"%PDF-1.4 second")
            payload = {"documents": [
                {
                    "id": "first", "title": "First", "course": "Math",
                    "category": "Skript", "source_repo": "erfanios/example",
                    "file_path": first.relative_to(ROOT).as_posix(),
                },
                {
                    "id": "second", "title": "Second", "course": "Math",
                    "category": "Skript", "source_repo": "erfanios/example",
                    "file_path": second.relative_to(ROOT).as_posix(),
                },
            ]}
            (ROOT / "pdfs.json").write_text(json.dumps([
                {"id": "old-source", "source_repo": "erfanios/example", "course": "Math", "category": "Skript", "title": "Old"},
                {"id": "keep", "source_repo": "erfanios/other", "course": "Other", "category": "Skript", "title": "Keep"},
            ]))
            payload.update({"source_repo": "erfanios/example", "replace_source": True})
            subprocess.run(
                [sys.executable, str(CATALOG_SCRIPT), "--dispatch-json", json.dumps(payload)],
                check=True,
            )
            entries = json.loads((ROOT / "pdfs.json").read_text())
            self.assertEqual({entry["id"] for entry in entries}, {"first", "second", "keep"})

    def test_empty_snapshot_removes_source_entries(self):
        (ROOT / "pdfs.json").write_text(json.dumps([
            {"id": "remove", "source_repo": "erfanios/example", "course": "Math", "category": "Skript", "title": "Remove"},
            {"id": "keep", "source_repo": "erfanios/other", "course": "Other", "category": "Skript", "title": "Keep"},
        ]))
        payload = {
            "source_repo": "erfanios/example",
            "replace_source": True,
            "documents": [],
        }
        subprocess.run(
            [sys.executable, str(CATALOG_SCRIPT), "--dispatch-json", json.dumps(payload)],
            check=True,
        )
        entries = json.loads((ROOT / "pdfs.json").read_text())
        self.assertEqual([entry["id"] for entry in entries], ["keep"])

    def test_replace_source_is_scoped_when_releases_share_a_repository(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temp:
            pdf = Path(temp) / "replacement.pdf"
            pdf.write_bytes(b"%PDF-1.4 replacement")
            publisher_repo = "erfanios/pdf-push-submodul"
            source_repo = "erfanios/analysis"
            other_source = "erfanios/stochastik"
            (ROOT / "pdfs.json").write_text(json.dumps([
                {
                    "id": "old-analysis",
                    "source_repo": publisher_repo,
                    "source_key": source_repo,
                    "course": "Math",
                    "category": "Skript",
                    "title": "Old analysis PDF",
                },
                {
                    "id": "keep-stochastik",
                    "source_repo": publisher_repo,
                    "source_key": other_source,
                    "course": "Stochastik",
                    "category": "Skript",
                    "title": "Keep stochastic PDF",
                },
            ]))
            payload = {
                "source_repo": publisher_repo,
                "source_key": source_repo,
                "replace_source": True,
                "documents": [{
                    "id": "analysis-approved",
                    "title": "Analysis PDF",
                    "course": "Math",
                    "category": "Skript",
                    "source_repo": publisher_repo,
                    "source_key": source_repo,
                    "file_path": pdf.relative_to(ROOT).as_posix(),
                }],
            }

            subprocess.run(
                [sys.executable, str(CATALOG_SCRIPT), "--dispatch-json", json.dumps(payload)],
                check=True,
            )

            entries = json.loads((ROOT / "pdfs.json").read_text())
            self.assertEqual(
                {entry["id"] for entry in entries},
                {"analysis-approved", "keep-stochastik"},
            )
            self.assertEqual(
                next(entry for entry in entries if entry["id"] == "analysis-approved")["source_key"],
                source_repo,
            )

    def test_pages_site_copies_only_catalog_pdfs(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as temp:
            temporary_root = Path(temp)
            approved = temporary_root / "approved.pdf"
            unlisted = temporary_root / "unlisted.pdf"
            approved.write_bytes(b"%PDF-1.4 approved")
            unlisted.write_bytes(b"%PDF-1.4 unlisted")
            entry = {
                "id": "approved",
                "title": "Approved",
                "course": "Math",
                "category": "Skript",
                "source_repo": "",
                "file_path": approved.relative_to(ROOT).as_posix(),
                "sha": hashlib.sha256(approved.read_bytes()).hexdigest(),
            }
            (ROOT / "pdfs.json").write_text(json.dumps([entry]))
            site = temporary_root / "site"
            subprocess.run(
                [sys.executable, str(CATALOG_SCRIPT), "--prepare-site", str(site)],
                check=True,
            )
            self.assertTrue((site / entry["file_path"]).is_file())
            self.assertFalse((site / unlisted.relative_to(ROOT)).exists())


if __name__ == "__main__":
    unittest.main()
