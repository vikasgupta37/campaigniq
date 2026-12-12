"""Allowlist source and validated scored traces. Keep development rollouts separate."""

import argparse
import json
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from evidence import CODE, ROOT, requests

SECRET = re.compile(
    rb"sk-(?:proj-)?[A-Za-z0-9_-]{24,}|-----BEGIN [A-Z ]*PRIVATE KEY-----"
)


def archive(name, files):
    destination = ROOT / name
    if destination.exists():
        raise FileExistsError(f"Move existing {name} aside first")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / name
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            for key, source in files.items():
                data = source.read_bytes()
                if SECRET.search(data):
                    raise ValueError(f"Review and redact {key}")
                z.writestr(key, data)
        with zipfile.ZipFile(path) as z:
            if z.testzip() or set(z.namelist()) != set(files):
                raise ValueError("archive mismatch")
            z.extractall(Path(tmp) / "clean")
        with destination.open("xb") as out:
            out.write(path.read_bytes())
    print(name, len(files), "members verified")


def package(mode):
    if mode == "transcript":
        traces = {}
        for path in (ROOT / "agent-trace/codex").glob("rollout-*.jsonl"):
            if path.is_symlink():
                raise ValueError("stage regular files only")
            with path.open(encoding="utf8") as f:
                for line in f:
                    json.loads(line)
            if path.stat().st_size:
                traces[path.relative_to(ROOT).as_posix()] = path
        if not traces:
            raise ValueError("Stage reviewed, redacted, closed Codex sessions first")
        archive("agent-trace.zip", traces)
        archive(
            "chat_transcript.zip", {k: ROOT / k for k in ["log.txt", "agent-trace.zip"]}
        )
        return
    files = {
        p.relative_to(CODE).as_posix(): p
        for glob in (
            "*.py",
            "docs/*.md",
            "tests/*.py",
            "evaluation/main.py",
            "evaluation/sample.md",
            "README.md",
            "requirements.txt",
            ".env.example",
        )
        for p in CODE.glob(glob)
    }
    for key in ["main.py", "README.md", "requirements.txt", "evaluation/main.py"]:
        if not files[key].stat().st_size:
            raise ValueError(key)
    if mode == "source":
        archive("CampaignIQ-source.zip", files)
        return
    subprocess.run(
        [sys.executable, str(CODE / "main.py"), "--evaluate-only"], check=True, cwd=ROOT
    )
    for report in ("evaluation/evaluation.md", "evaluation/usage_report.md"):
        files[report] = CODE / report
    evaluation = files["evaluation/evaluation.md"].read_text(encoding="utf8")
    usage = files["evaluation/usage_report.md"].read_text(encoding="utf8")
    for r in requests(False):
        key = f"traces/{r.case_id}.json"
        files[key] = CODE / key
        trace = json.loads(files[key].read_text(encoding="utf8"))
        if (
            f"- {r.case_id} **" not in evaluation
            or trace["run"] not in usage
            or trace["run"] not in evaluation
            or not trace["calls"]
        ):
            raise ValueError("trace or report mismatch " + r.case_id)
    archive("code.zip", files)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["source", "code", "transcript"])
    package(parser.parse_args().mode)
