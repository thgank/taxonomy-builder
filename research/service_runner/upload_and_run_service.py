from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path
from typing import Any

from research.datasets.schema import ResearchDocument


DEFAULT_PARAMS = {
    "method_term_extraction": "both",
    "method_taxonomy": "hybrid",
    "max_terms": 220,
    "min_freq": 2,
    "min_doc_freq": 2,
    "min_term_quality_score": 0.40,
    "min_parent_doc_freq": 3,
    "similarity_threshold": 0.58,
    "enable_stage_c_global_optimizer": True,
    "selector_include_rejected_candidates": True,
    "synthetic_parent_induction_enabled": True,
    "synthetic_parent_global_root_enabled": True,
}


def run_service_pipeline(
    docs: list[ResearchDocument],
    *,
    output_dir: str | Path,
    base_url: str = "http://localhost:8080",
    api_key: str = "dev-api-key-change-me",
    collection_name: str = "research-run",
    params: dict[str, Any] | None = None,
    dry_run: bool = False,
    poll_interval_sec: float = 2.0,
    poll_max_attempts: int = 900,
) -> dict[str, Any]:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    if dry_run:
        result = {
            "status": "DRY_RUN",
            "document_count": len(docs),
            "params": {**DEFAULT_PARAMS, **(params or {})},
        }
        (output_dir / "service_dry_run.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        return result

    import httpx

    headers = {"X-API-Key": api_key}
    with httpx.Client(timeout=60.0) as client:
        health = client.get(f"{base_url}/actuator/health")
        health.raise_for_status()
        collection_resp = client.post(
            f"{base_url}/api/collections",
            headers={**headers, "Content-Type": "application/json"},
            json={"name": collection_name, "description": "research experiment run"},
        )
        collection_resp.raise_for_status()
        collection_id = collection_resp.json()["id"]
        files = _write_temp_documents(docs)
        try:
            with _open_files(files) as opened:
                upload_resp = client.post(
                    f"{base_url}/api/collections/{collection_id}/documents:upload",
                    headers=headers,
                    files=[("files", item) for item in opened],
                )
            upload_resp.raise_for_status()
        finally:
            for path in files:
                path.unlink(missing_ok=True)
        job_resp = client.post(
            f"{base_url}/api/collections/{collection_id}/jobs",
            headers={**headers, "Content-Type": "application/json"},
            json={"type": "FULL_PIPELINE", "params": {**DEFAULT_PARAMS, **(params or {})}},
        )
        job_resp.raise_for_status()
        job = job_resp.json()
        job_id = job["id"]
        taxonomy_id = job["taxonomyVersionId"]
        final_job = _poll_job(client, base_url, headers, job_id, poll_interval_sec, poll_max_attempts)
        events = client.get(f"{base_url}/api/jobs/{job_id}/events", headers=headers)
        events.raise_for_status()
        taxonomy = client.get(f"{base_url}/api/taxonomies/{taxonomy_id}", headers=headers)
        taxonomy.raise_for_status()
        export = client.get(
            f"{base_url}/api/taxonomies/{taxonomy_id}/export?format=json&include_orphans=true",
            headers=headers,
        )
        export.raise_for_status()
    artifacts = {
        "collection_id": collection_id,
        "job_id": job_id,
        "taxonomy_id": taxonomy_id,
        "job": final_job,
        "events": events.json(),
        "taxonomy": taxonomy.json(),
        "export": export.json(),
    }
    for name, value in artifacts.items():
        (output_dir / f"{name}.json").write_text(
            json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
    return artifacts


def _poll_job(client, base_url: str, headers: dict[str, str], job_id: str, interval: float, attempts: int):
    for _idx in range(attempts):
        time.sleep(interval)
        resp = client.get(f"{base_url}/api/jobs/{job_id}", headers=headers)
        resp.raise_for_status()
        payload = resp.json()
        if payload.get("status") in {"SUCCESS", "FAILED", "CANCELLED"}:
            if payload.get("status") != "SUCCESS":
                raise RuntimeError(f"Service job ended with status={payload.get('status')}")
            return payload
    raise TimeoutError(f"Service job did not finish after {attempts} attempts")


def _write_temp_documents(docs: list[ResearchDocument]) -> list[Path]:
    out: list[Path] = []
    for idx, doc in enumerate(docs):
        handle = tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            suffix=f"_{idx}.txt",
            prefix="taxonomy_research_",
            delete=False,
        )
        with handle:
            handle.write(doc.text)
        out.append(Path(handle.name))
    return out


class _open_files:
    def __init__(self, paths: list[Path]):
        self.paths = paths
        self.handles = []

    def __enter__(self):
        self.handles = [path.open("rb") for path in self.paths]
        return self.handles

    def __exit__(self, *_exc):
        for handle in self.handles:
            handle.close()
        return False
