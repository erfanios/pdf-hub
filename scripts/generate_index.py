#!/usr/bin/env python3
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    catalog_path = ROOT / "pdfs.json"
    entries = json.loads(catalog_path.read_text(encoding="utf-8"))
    if not isinstance(entries, list):
        raise ValueError("pdfs.json must contain a JSON array")

    template = """<!doctype html>
<html lang="de">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>PDF Hub</title>
  <style>
    body { font-family: system-ui, sans-serif; margin: 0; background: #f6f7f9; color: #172033; }
    main { max-width: 1100px; margin: 0 auto; padding: 2rem 1rem; }
    h1 { margin-top: 0; }
    .filters { display: flex; gap: .75rem; flex-wrap: wrap; margin-bottom: 1rem; }
    input, select { font: inherit; padding: .65rem; border: 1px solid #bdc4d0; border-radius: .4rem; background: white; }
    #search { flex: 1 1 260px; }
    table { width: 100%; border-collapse: collapse; background: white; }
    th, td { text-align: left; padding: .75rem; border-bottom: 1px solid #e5e7eb; }
    th { background: #eef1f5; }
    a { color: #175cd3; }
    .sha { font-family: ui-monospace, monospace; font-size: .8rem; }
    .empty { padding: 2rem; text-align: center; color: #667085; }
    @media (max-width: 700px) { table, tbody, tr, td { display: block; } thead { display: none; } tr { border-bottom: 1px solid #ddd; } td { border: 0; } td::before { content: attr(data-label); display: block; font-weight: 700; } }
  </style>
</head>
<body>
  <main>
    <h1>PDF Hub</h1>
    <div class="filters">
      <input id="search" type="search" placeholder="Titel oder Fach suchen" aria-label="PDF suchen">
      <select id="course"><option value="">Alle Fächer</option></select>
      <select id="category"><option value="">Alle Kategorien</option></select>
    </div>
    <table>
      <thead><tr><th>Titel</th><th>Fach</th><th>Kategorie</th><th>Stand / SHA</th><th>PDF</th></tr></thead>
      <tbody id="rows"></tbody>
    </table>
  </main>
  <script>
    const catalog = __CATALOG__;
    const tbody = document.querySelector("#rows");
    const courseFilter = document.querySelector("#course");
    const categoryFilter = document.querySelector("#category");
    const searchFilter = document.querySelector("#search");

    function fillOptions(select, key) {
      [...new Set(catalog.map(entry => entry[key]).filter(Boolean))]
        .sort((a, b) => a.localeCompare(b))
        .forEach(value => select.add(new Option(value, value)));
    }
    fillOptions(courseFilter, "course");
    fillOptions(categoryFilter, "category");

    function render() {
      const query = searchFilter.value.trim().toLocaleLowerCase();
      const rows = catalog.filter(entry =>
        (!courseFilter.value || entry.course === courseFilter.value) &&
        (!categoryFilter.value || entry.category === categoryFilter.value) &&
        (!query || `${entry.title} ${entry.course} ${entry.category}`.toLocaleLowerCase().includes(query))
      );
      tbody.innerHTML = rows.length ? rows.map(entry => {
        const sha = entry.sha ? entry.sha.slice(0, 12) : "-";
        const date = entry.updated_at ? escapeHtml(entry.updated_at) : "-";
        return `<tr>
          <td data-label="Titel">${escapeHtml(entry.title)}</td>
          <td data-label="Fach">${escapeHtml(entry.course)}</td>
          <td data-label="Kategorie">${escapeHtml(entry.category)}</td>
          <td data-label="Stand / SHA"><span title="${escapeHtml(entry.sha || "")}">${date}<br><span class="sha">${sha}</span></span></td>
          <td data-label="PDF"><a href="./${entry.file_path.split("/").map(encodeURIComponent).join("/")}" target="_blank" rel="noopener">Öffnen</a></td>
        </tr>`;
      }).join("") : '<tr><td class="empty" colspan="5">Keine PDFs gefunden.</td></tr>';
    }

    function escapeHtml(value) {
      const element = document.createElement("span");
      element.textContent = String(value);
      return element.innerHTML;
    }
    [searchFilter, courseFilter, categoryFilter].forEach(element =>
      element.addEventListener(element === searchFilter ? "input" : "change", render));
    render();
  </script>
</body>
</html>
"""
    (ROOT / "index.html").write_text(template.replace("__CATALOG__", json.dumps(entries, ensure_ascii=False)), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
