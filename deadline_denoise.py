"""Profile and submit with temporary, recoverable Deadline cache receipts."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import re
import shutil
from asset_paths import prepare_project_directory
from pathlib import Path
import sys

import app_cache
import deadline_client as client
from nuke_denoise import emit, run as profile
from nuke_denoise_display import DenoiseCancelled


def save_receipt(path, data):
    # A sibling replacement ensures a crash cannot leave a truncated receipt.
    temp = path.with_suffix(".pending")
    temp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    temp.replace(path)


def submission_paths(request):
    """Share active locks across workers without writing into the shot."""
    options = request["deadline"]
    token = options["submission_id"]
    if not re.fullmatch(r"[a-f0-9]{32}", token):
        raise ValueError("Invalid submission ID.")
    shot_key = hashlib.sha256(str(Path(options["shot_dir"]).resolve()).encode()).hexdigest()
    source_key = hashlib.sha256(str(Path(request["source"]).resolve()).encode()).hexdigest()
    metadata = app_cache.cache_directory("temp") / "deadline-submissions" / shot_key
    return metadata / (token + ".json"), metadata / (source_key + ".lock")


def receipt_paths(request):
    cached, _ = submission_paths(request)
    legacy = Path(request["deadline"]["shot_dir"]) / "shot_assets/deadline" / cached.name
    return cached, legacy


def _remove_receipt(path):
    receipt = json.loads(path.read_text())
    lock = Path(receipt["lock"])
    if lock.parent == path.parent and lock.exists() and lock.read_text() == str(path):
        lock.unlink()
    path.with_suffix(".pending").unlink(missing_ok=True)
    path.unlink(missing_ok=True)
    try:
        path.parent.rmdir()
        if path.parent.parent.name == "deadline-submissions":
            path.parent.parent.rmdir()
    except OSError:
        pass  # Another submission may still own files in the shared directory.


def _owned_workspace(directory):
    if directory is None:
        return None
    directory = Path(directory).resolve()
    temp_root = app_cache.cache_directory("temp").resolve()
    return directory if directory.parent == temp_root and directory.name.startswith("denoise-") else None


def cleanup_workspace(directory):
    """Remove only a desktop-owned denoise workspace inside the temp cache."""
    directory = _owned_workspace(directory)
    if directory is None:
        return False
    if directory.exists():
        shutil.rmtree(directory)
    return True


def _supervisor_alive(receipt):
    import psutil
    try:
        process = psutil.Process(receipt["supervisor_pid"])
        return process.create_time() == receipt["supervisor_created"] and process.is_running()
    except (psutil.NoSuchProcess, KeyError):
        return False
    except psutil.AccessDenied:
        return True


def cleanup_submission(request, result):
    """Acknowledge a known result after the desktop has recovered it."""
    if result.get("stage") not in {"submitted", "failed", "cancelled"}:
        return False
    for path in receipt_paths(request):
        if path.exists():
            receipt = json.loads(path.read_text())
            if receipt["status"] in {"submitting", "unknown"}:
                return False
            if receipt["status"] == "preparing" and _supervisor_alive(receipt):
                return False
            _remove_receipt(path)
    return True


@app_cache.temporary_cache_task
@app_cache.temporary_cache_lease()
def run(request_path, notify=emit):
    import os
    import psutil
    path = Path(request_path).resolve()
    directory = path.parent
    request = json.loads(path.read_text())
    options = request["deadline"]
    token = options["submission_id"]
    if not re.fullmatch(r"[a-f0-9]{32}", token):
        raise ValueError("Invalid submission ID.")
    receipt_path, lock = submission_paths(request)
    metadata = receipt_path.parent
    legacy_receipt = receipt_paths(request)[1]
    legacy_lock = legacy_receipt.parent / lock.name
    def cancelled():
        return (directory / "cancel").exists()
    acquired = attempted = False
    receipt = {"submission_id": token, "source": request["source"], "output_pattern": request["output_pattern"],
               "created": datetime.now(timezone.utc).isoformat(), "status": "preparing", "lock": str(lock),
               "supervisor_pid": os.getpid(), "supervisor_created": psutil.Process().create_time(),
               "directory": str(directory)}
    result = None
    try:
        previous = next((candidate for candidate in (receipt_path, legacy_receipt) if candidate.exists()), None)
        if previous is not None:
            old = json.loads(previous.read_text())
            if old["status"] == "submitted":
                result = {"stage": "submitted", "job_id": old["job_id"], "receipt": str(previous)}
                return result
            raise RuntimeError(f"This submission was already attempted. Review receipt before explicitly retrying: {previous}")
        if sys.platform != "linux":
            raise RuntimeError("Deadline denoise submission currently requires Linux Shotbox.")
        executable = client.discover_client(options.get("client", ""))
        notify({"stage": "deadline_preflight", "message": "Checking Deadline repository and shared paths…"})
        info = client.repository_info(executable, cancelled=cancelled, directory=directory)
        client.validate_options(options, info)
        client.validate_destination([request["source"], request["output_pattern"]], options, info,
                                    executable, cancelled=cancelled, directory=directory)
        match = re.search(r"Nuke(17\.\d+v\d+)(?:[/\\]|$)", request["nuke"], re.I)
        if not match:
            raise RuntimeError("Cannot identify exact Nuke build from executable path; use its versioned installation path.")
        client.validate_version(match[1], info, options["platforms"])
        if legacy_lock.exists():
            raise RuntimeError(f"An active or unresolved legacy submission exists for this clip. Reconcile its receipt: {legacy_lock.read_text()}")
        prepare_project_directory(metadata)
        try:
            with lock.open("x", encoding="utf-8") as stream:
                stream.write(str(receipt_path))
        except FileExistsError:
            raise RuntimeError(f"An active or unresolved submission exists for this clip. Reconcile its receipt: {lock.read_text()}")
        acquired = True
        receipt["repository"] = info["repository"]
        receipt["machine_list"] = options.get("machine_list", "")
        receipt["platforms"] = options["platforms"]
        receipt["path_mappings"] = info.get("path_mappings", {})
        receipt["chunked"] = options.get("chunked", True)
        receipt["chunk_size"] = options.get("chunk_size", 10)
        receipt["concurrent_tasks"] = options.get("concurrent_tasks", 1)
        save_receipt(receipt_path, receipt)
        request.update(profile_only=True, deadline_repository=info)
        path.write_text(json.dumps(request, indent=2))

        def relay(event):
            if event["stage"] not in {"prepared", "complete", "failed", "cancelled"}:
                notify(event)

        prepared = profile(path, notify=relay)
        if prepared["stage"] != "prepared":
            result = prepared
            receipt.update(status=prepared["stage"], error=prepared.get("error", ""))
            return result
        args = client.submission_files(directory, request, prepared, info)
        if cancelled():
            raise DenoiseCancelled("Cancelled before submission; no farm job was created.")
        receipt.update(status="submitting", first=prepared["first"], last=prepared["last"],
                       nuke_version=prepared["nuke_version"], profile_sha256=hashlib.sha256(Path(args[-1]).read_bytes()).hexdigest())
        save_receipt(receipt_path, receipt)
        notify({"stage": "submitting", "message": "Submitting prepared clip to Deadline…"})
        attempted = True
        output = client.command(executable, args, cancelled=cancelled, timeout=120, directory=directory)
        job_id = client.parse_job_id(output)
        receipt.update(status="submitted", job_id=job_id, response=output)
        result = {"stage": "submitted", "job_id": job_id, "receipt": str(receipt_path),
                  "message": "Queued in Deadline; monitor and cancel the render in Deadline Monitor."}
    except DenoiseCancelled as exc:
        receipt.update(status="cancelled", error=str(exc))
        result = {"stage": "cancelled", "error": str(exc)}
    except Exception as exc:
        status = "unknown" if attempted else "failed"
        receipt.update(status=status, error=str(exc))
        result = {"stage": "submission_unknown" if attempted else "failed", "error": str(exc),
                  "receipt": str(receipt_path)}
    finally:
        if acquired:
            save_receipt(receipt_path, receipt)
            if receipt["status"] not in {"submitting", "unknown"}:
                lock.unlink(missing_ok=True)
        if result is not None:
            result = {**result, "directory": str(directory)}
            (directory / "result.json").write_text(json.dumps(result, indent=2))
            notify(result)
    return result


def recover_result(request, fallback):
    """A cached farm receipt takes precedence over a crashed local worker."""
    path = next((candidate for candidate in receipt_paths(request) if candidate.exists()), None)
    if path is not None:
        receipt = json.loads(path.read_text())
        if receipt["status"] == "submitted":
            return {"stage": "submitted", "job_id": receipt["job_id"], "receipt": str(path)}
        if receipt["status"] in {"submitting", "unknown"}:
            return {"stage": "submission_unknown", "receipt": str(path),
                    "error": "Supervisor stopped during submission. Reconcile this receipt before retrying."}
    if fallback.get("stage") == "prepared":
        return {"stage": "failed", "error": "Profiling finished but submission did not start. Select this clip to retry."}
    return fallback


def _finish_reconciliation(path, receipt):
    directory = _owned_workspace(receipt.get("directory"))
    if directory is not None and directory.exists():
        from nuke_denoise_display import stop_recorded_children
        if stop_recorded_children(directory, force=True):
            raise RuntimeError("Local denoise cleanup is still running. Reconcile again when those processes have stopped.")
    _remove_receipt(path)
    cleanup_workspace(directory)
    return receipt


@app_cache.temporary_cache_task
@app_cache.temporary_cache_lease()
def reconcile(path, executable):
    path = Path(path).resolve()
    receipt = json.loads(path.read_text())
    if receipt["status"] == "preparing":
        alive = _supervisor_alive(receipt)
        if alive:
            raise RuntimeError("This clip is still being prepared. Cancel it in Shotbox before reconciling.")
        receipt.update(status="failed", error="Preparation supervisor exited before farm submission.")
        save_receipt(path, receipt)
        return _finish_reconciliation(path, receipt)
    if receipt["status"] not in {"unknown", "submitting"}:
        return _finish_reconciliation(path, receipt)
    response = client.command(client.discover_client(executable), ["-ExecuteScript",
                              Path(__file__).with_name("deadline_probe.py"), "reconcile", receipt["submission_id"]])
    jobs = json.loads(next(line.removeprefix("SHOTBOX_DEADLINE ") for line in response.splitlines()
                           if line.startswith("SHOTBOX_DEADLINE ")))["jobs"]
    if len(jobs) != 1:
        raise RuntimeError("Could not identify exactly one job. Leave the receipt locked and inspect Deadline Monitor; do not resubmit automatically.")
    receipt.update(status="submitted", job_id=jobs[0])
    save_receipt(path, receipt)
    return _finish_reconciliation(path, receipt)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--request")
    selection.add_argument("--reconcile", type=Path)
    parser.add_argument("--client", default="")
    args = parser.parse_args()
    if args.reconcile:
        print(json.dumps(reconcile(args.reconcile, args.client), indent=2))
    else:
        result = run(args.request)
        sys.exit(0 if result["stage"] == "submitted" else 1)
