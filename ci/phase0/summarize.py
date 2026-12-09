#!/usr/bin/env python3
"""Turn per-group Phase 0 metrics into a Markdown report and a JSON summary.

usage: summarize.py <metrics-root> <out.md> <out.json> [jobs.json]

<metrics-root> holds one directory per group (metrics-<group>/), each with
runner.json, toolchain.json, events.jsonl, samples.csv, sizes.json and
archives.jsonl as written by the ci/phase0/*.ps1 scripts. jobs.json is the
optional GitHub API listing of this run's jobs (for step durations).
"""
import csv, json, re, sys
from datetime import datetime
from pathlib import Path

GIB = 1024 ** 3


_TS = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d+))?(Z|[+-]\d\d:\d\d)?$")


def ts(s):
    """Parse ISO-8601 with any number of fractional digits (PowerShell writes 7)."""
    m = _TS.match(s.strip())
    if not m:
        raise ValueError(s)
    frac = (m.group(2) or "0")[:6].ljust(6, "0")
    tz = m.group(3) or "Z"
    tz = "+00:00" if tz == "Z" else tz
    return datetime.fromisoformat(f"{m.group(1)}.{frac}{tz}")


def load_jsonl(p):
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip().lstrip("﻿")
        if line:
            out.append(json.loads(line))
    return out


def load_json(p):
    return json.loads(p.read_text(encoding="utf-8-sig")) if p.exists() else {}


def load_samples(p):
    if not p.exists():
        return []
    rows = []
    with p.open(encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            try:
                r["t"] = ts(r["t_utc"])
            except Exception:
                continue
            for k in ("c_free_gb", "d_free_gb", "mem_used_gb", "mem_total_gb", "commit_used_gb",
                      "commit_limit_gb", "pagefile_used_mb", "pagefile_peak_mb", "cpu_pct",
                      "top_proc_ws_gb", "compiler_procs"):
                try:
                    r[k] = float(r[k])
                except (TypeError, ValueError, KeyError):
                    r[k] = None
            rows.append(r)
    return rows


def window_stats(samples, start, end, base_free):
    w = [s for s in samples if start <= s["t"] <= end]
    if not w:
        return {}

    def mx(k):
        v = [s[k] for s in w if s[k] is not None]
        return max(v) if v else None

    free = [s["c_free_gb"] for s in w if s["c_free_gb"] is not None]
    top = max(w, key=lambda s: s["top_proc_ws_gb"] or 0)
    cpu = [s["cpu_pct"] for s in w if s["cpu_pct"] is not None]
    return {
        "samples": len(w),
        "min_c_free_gb": min(free) if free else None,
        "peak_disk_growth_gb": round(base_free - min(free), 2) if free and base_free is not None else None,
        "peak_mem_used_gb": mx("mem_used_gb"),
        "mem_total_gb": mx("mem_total_gb"),
        "peak_commit_gb": mx("commit_used_gb"),
        "commit_limit_gb": mx("commit_limit_gb"),
        "peak_pagefile_mb": mx("pagefile_peak_mb"),
        "peak_single_process_gb": top["top_proc_ws_gb"],
        "peak_single_process": top["top_proc"],
        "avg_cpu_pct": round(sum(cpu) / len(cpu), 1) if cpu else None,
        "max_parallel_compilers": mx("compiler_procs"),
    }


def summarize_group(d):
    group = d.name.removeprefix("metrics-")
    events = load_jsonl(d / "events.jsonl")
    samples = load_samples(d / "samples.csv")
    job_start = next((e for e in events if e["event"] == "job_start"), None)
    job_end = next((e for e in events if e["event"] == "job_end"), None)
    base_free = job_start["c_free_gb"] if job_start else None
    last_t = samples[-1]["t"] if samples else None
    stages, open_ = [], {}
    for e in events:
        if e["event"] == "stage_start":
            open_[e["stage"]] = e
        elif e["event"] == "stage_end":
            st = open_.pop(e["stage"], None)
            rec = {"stage": e["stage"], "exit_code": e["exit_code"], "seconds": e["seconds"],
                   "cache_key": e.get("cache_key"), "status": "ok" if e["exit_code"] == 0 else "failed"}
            if st:
                rec.update(window_stats(samples, ts(st["t_utc"]), ts(e["t_utc"]), base_free))
            stages.append(rec)
    for name, st in open_.items():  # killed by the step timeout
        end = last_t or ts(st["t_utc"])
        rec = {"stage": name, "exit_code": None, "status": "killed (timeout?)",
               "seconds": round((end - ts(st["t_utc"])).total_seconds(), 1)}
        rec.update(window_stats(samples, ts(st["t_utc"]), end, base_free))
        stages.append(rec)
    job = {}
    if job_start and samples:
        end = ts(job_end["t_utc"]) if job_end else last_t
        job = window_stats(samples, ts(job_start["t_utc"]), end, base_free)
        job["seconds"] = round((end - ts(job_start["t_utc"])).total_seconds(), 1)
    return {
        "group": group,
        "runner": load_json(d / "runner.json"),
        "toolchain": load_json(d / "toolchain.json"),
        "stages": stages,
        "job": job,
        "sizes": load_json(d / "sizes.json"),
        "archives": load_jsonl(d / "archives.jsonl"),
        "build_job_completed": bool(job_end),
    }


def fmt(v, unit="", nd=1):
    if v is None:
        return "–"
    if isinstance(v, float):
        return f"{v:.{nd}f}{unit}"
    return f"{v}{unit}"


def gib(b):
    return None if b is None else b / GIB


def main():
    root, out_md, out_json = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    jobs = load_json(Path(sys.argv[4])) if len(sys.argv) > 4 else {}
    groups = [summarize_group(d) for d in sorted(root.glob("metrics-*")) if d.is_dir()]
    md = ["# Phase 0 feasibility report", ""]
    if groups:
        g0 = groups[0]
        r, t = g0["runner"], g0["toolchain"]
        md += [f"- tdesktop: `{r.get('tdesktop_sha', '?')}`, prepare.py sha256 `{r.get('prepare_py_sha256', '?')[:16]}…`",
               f"- Runner: {r.get('runner', {}).get('image_os')} {r.get('runner', {}).get('image_version')}, "
               f"{r.get('runner', {}).get('processors')} CPU, {r.get('runner', {}).get('memory_gb')} GB RAM, "
               f"C: free {r.get('c_free_before_cleanup_gb')} → {r.get('c_free_after_cleanup_gb')} GB after cleanup "
               f"(D: {r.get('d_free_after_cleanup_gb')} GB)",
               f"- Toolchain: VCTools {t.get('vc_tools_version')}, SDK {t.get('windows_sdk_version')}, "
               f"{t.get('cmake')}, {t.get('python')}, mode `{t.get('mode') or 'full'}`, Qt {t.get('qt')}", ""]
    md += ["## Stages", "",
           "| Group | Stage | Status | Wall (min) | Disk growth peak (GB) | Min C: free (GB) | Peak RAM used (GB) | Peak commit (GB) | Pagefile peak (MB) | Largest process (GB) | Avg CPU % | Unpruned (GiB) | Pruned (GiB) |",
           "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for g in groups:
        libs = g["sizes"].get("libraries", {}) if g["sizes"] else {}
        tp = g["sizes"].get("thirdparty", {}) if g["sizes"] else {}
        for s in g["stages"]:
            sz = libs.get(s["stage"]) or tp.get(s["stage"]) or {}
            md.append("| {} | {} | {} | {} | {} | {} | {} | {} | {} | {} | {} | {} | {} |".format(
                g["group"], s["stage"], s["status"], fmt(s["seconds"] / 60),
                fmt(s.get("peak_disk_growth_gb")), fmt(s.get("min_c_free_gb")),
                fmt(s.get("peak_mem_used_gb")), fmt(s.get("peak_commit_gb")),
                fmt(s.get("peak_pagefile_mb"), nd=0),
                f"{fmt(s.get('peak_single_process_gb'))} ({s.get('peak_single_process', '')})",
                fmt(s.get("avg_cpu_pct")), fmt(gib(sz.get("unpruned")), nd=2), fmt(gib(sz.get("pruned")), nd=2)))
    md += ["", "## Jobs", "",
           "| Group | Build wall (min) | Disk growth peak (GB) | Min C: free (GB) | Peak RAM (GB) | Peak commit (GB) | Libraries unpruned → pruned (GiB) | Archives |",
           "|---|---:|---:|---:|---:|---:|---|---|"]
    for g in groups:
        j, sz = g["job"], g["sizes"] or {}
        arch = "; ".join(f"{a['action']} {a.get('label') or a['file']}: {a['bytes'] / GIB:.2f} GiB / {a['seconds'] / 60:.1f} min ({a['format']})"
                         for a in g["archives"])
        md.append("| {} | {} | {} | {} | {} | {} | {} → {} | {} |".format(
            g["group"], fmt((j.get("seconds") or 0) / 60 if j else None), fmt(j.get("peak_disk_growth_gb")),
            fmt(j.get("min_c_free_gb")), fmt(j.get("peak_mem_used_gb")), fmt(j.get("peak_commit_gb")),
            fmt(gib(sz.get("libraries_total_unpruned")), nd=2), fmt(gib(sz.get("libraries_total_pruned")), nd=2), arch or "–"))
    if jobs.get("jobs"):
        md += ["", "## GitHub job/step durations", "", "| Job | Step | Conclusion | Minutes |", "|---|---|---|---:|"]
        for jb in jobs["jobs"]:
            for st in jb.get("steps", []):
                if st.get("started_at") and st.get("completed_at"):
                    mins = (ts(st["completed_at"]) - ts(st["started_at"])).total_seconds() / 60
                    if mins >= 0.5:
                        md.append(f"| {jb['name']} | {st['name']} | {st.get('conclusion')} | {mins:.1f} |")
    out_md.write_text("\n".join(md) + "\n", encoding="utf-8")
    out_json.write_text(json.dumps(groups, indent=2, default=str), encoding="utf-8")
    print("\n".join(md))


if __name__ == "__main__":
    main()
