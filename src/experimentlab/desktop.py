"""Package the Power BI report built from the current run."""
import hashlib
import io
import json
import zipfile


def powerbi_zip(root):
    """Collect only project definitions. Local Desktop caches can contain user settings."""
    path = root / "powerbi" / "project"
    bim = path / "ExperimentLab.SemanticModel/model.bim"
    if not (path / "ExperimentLab.pbip").is_file() or not bim.is_file():
        return None
    run_id = hashlib.sha256((root / "reports/results.json").read_bytes()).hexdigest()[:16]
    annotations = json.loads(bim.read_text(encoding="utf-8"))["model"]["annotations"]
    if {"name": "ExperimentLabRun", "value": run_id} not in annotations:
        return None
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
        for file in sorted(path.rglob("*")):
            rel = file.relative_to(path)
            if any(p.startswith(".") for p in rel.parts) or not file.is_file() or file.is_symlink():
                continue
            if file.suffix in {".pbip", ".pbir", ".pbism", ".bim", ".json", ".tmdl"}:
                bundle.write(file, rel.as_posix())
    return archive.getvalue()
