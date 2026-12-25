# PDF Hub

Der Hub sammelt freigegebene LaTeX-PDFs und veröffentlicht sie als GitHub-Pages-Seite.

## PDF manuell hinzufügen

Lege eine Datei unter `pdfs/<fach>/<datei>.pdf` ab und führe:

```sh
python3 scripts/catalog.py --sync-manual
python3 scripts/catalog.py --verify
python3 scripts/generate_index.py
```

Das Fachelement wird aus dem Unterordner abgeleitet. Titel und Kategorie sind danach in `pdfs.json` bearbeitbar.

## Automatisches Update

Ein Quell-Repository kann `repository_dispatch` mit dem Typ `pdf-updated` senden. Die Workflow-Integration erwartet folgende Felder:

```json
{
  "source_repo": "erfanios/pdf-push-submodul",
  "source_key": "erfanios/stochastik",
  "replace_source": true,
  "documents": [
    {
      "id": "erfanios-stochastik-stochastik-spickzettel",
      "title": "Stochastik Spickzettel",
      "course": "Stochastik",
      "category": "Spickzettel",
      "source_repo": "erfanios/pdf-push-submodul",
      "source_key": "erfanios/stochastik",
      "release_url": "https://github.com/erfanios/pdf-push-submodul/releases/download/stochastik-pdf-latest/stochastik-spickzettel.pdf",
      "sha": "optional; wird bei Download verifiziert",
      "updated_at": "2026-12-25"
    }
  ]
}
```

`source_repo` bezeichnet das Repository mit dem Release-Asset; `source_key`
identifiziert das Quell-Repository, dessen Katalogeinträge ersetzt werden.
`release_url` muss eine HTTPS-GitHub-Asset-Adresse im angegebenen `source_repo`
sein. Alternativ kann `file_path` eine vorhandene PDF-Datei in diesem Repository
referenzieren.

Für private Quell-Repositories muss das Secret `SOURCE_REPO_READ_TOKEN` in den
Repository-Secrets von `pdf-hub` gesetzt sein. Verwende ein Fine-grained PAT
mit ausschließlichem Zugriff auf `erfanios/pdf-push-submodul` und der Berechtigung
**Contents: read**. Der Hub lädt das Release-Asset über die GitHub-API und
leitet den Token nicht an den temporären Download-Host weiter.

Release-PDFs werden für den Pages-Build geladen und aus dem Pages-Artefakt
bereitgestellt; sie werden nicht in die Git-Historie des Hubs aufgenommen.
Batch-Dispatches mit `replace_source: true` ersetzen den Katalogeintragssatz
dieses `source_key`, einschließlich einer leeren Liste zum Entfernen aller
seiner Einträge. So können mehrere Quell-Repositories dieselbe Publisher-Release-
Repository verwenden, ohne sich gegenseitig aus dem Katalog zu entfernen.

## Deployment prüfen

```sh
python3 scripts/catalog.py --verify
python3 scripts/generate_index.py
python3 -m unittest discover -s tests -v
python3 -m http.server 8000
```

Die Seite ist unter `http://localhost:8000/` erreichbar.
