"""Bounded actual-inspection approval application. No model can manufacture a pass.

The trusted coordinator registers actual worker identities and applies independent
receipts. Hashes bind evidence; they do not prove a worker viewed or listened to it.
"""
from __future__ import annotations

import json
import re
import secrets
import shutil
import subprocess
from datetime import timedelta
from pathlib import Path

from .instagram_queue import _clock, _file_hash, _json, _stamp, _review_day_bounds
from .library import LibraryError
from .queue_policy import (PARAMETERS, QUALITY_VERSION, QueuePolicyStore, control, current_rows,
                           baseline, digest, enabled, holds, neutral_model, ready_cover, rights, valid_render)


def artifact(path):
    path = Path(path).expanduser().resolve()
    try:
        return {"path": str(path), "sha256": _file_hash(path)}
    except OSError as exc:
        raise LibraryError("Required evidence artifact missing or unreadable: " + str(path)) from exc


def check_artifact(raw):
    if not isinstance(raw, dict) or not raw.get("path") or not re.fullmatch(r"[0-9a-f]{64}", str(raw.get("sha256", ""))):
        raise LibraryError("Evidence requires an actual path and SHA256")
    actual = artifact(raw["path"])
    if actual["sha256"] != raw["sha256"]:
        raise LibraryError("Evidence artifact changed or was forged")
    return actual


def require_text(value, field):
    if not isinstance(value, str) or len(value.strip()) < 12:
        raise LibraryError("Specific findings required: " + field)
    return value.strip()


def roles_checked(roles):
    required = ("coordinator", "intake", "research", "inspection", "review")
    if not isinstance(roles, dict) or any(not isinstance(roles.get(r), str) or not re.fullmatch(r"/root(?:/[a-z0-9_]+)+", roles[r]) for r in required[1:]):
        raise LibraryError("Record actual canonical intake, research, inspection and review workers")
    if not isinstance(roles.get("coordinator"), str) or not re.fullmatch(r"/root(?:/[a-z0-9_]+)*", roles["coordinator"]):
        raise LibraryError("Record the actual coordinator")
    if len({roles[r] for r in required}) != len(required):
        raise LibraryError("Actual coordinator/intake/research/inspection/review identities must differ")
    for name in ("intake_receipt", "research_receipt", "resource_manifest", "role_manifest_artifact"):
        checked = check_artifact(roles.get(name))
        try:
            content = json.loads(Path(checked["path"]).read_text())
        except (OSError, ValueError) as exc:
            raise LibraryError("Actual role receipt must be readable JSON") from exc
        if name == "intake_receipt" and content.get("agent_id") != roles["intake"]:
            raise LibraryError("Intake receipt actual identity differs")
        if name == "research_receipt" and content.get("researcher_agent", content.get("agent_id")) != roles["research"]:
            raise LibraryError("Formal research receipt actual identity differs")
        if name == "role_manifest_artifact" and any(content.get(r) != roles[r] for r in required):
            raise LibraryError("Actual role manifest content differs")
    return roles


def state_for(db, row):
    permission = rights(db, row)
    latest = db.execute("SELECT id FROM reel_review_events WHERE reel_id=? ORDER BY id DESC LIMIT 1", (row["id"],)).fetchone()
    recipe = artifact(row["recipe_path"])
    captions = artifact(row["captions_path"]) if row.get("captions_path") else None
    if not captions:
        raise LibraryError("Retained captions artifact required")
    return {"reel_id": row["id"], "version_id": row["version_id"], "render_sha256": row["sha256"],
            "reel_status": row["status"], "latest_review_event_id": latest[0] if latest else None,
            "source_rights_digest": digest(permission), "recipe_sha256": recipe["sha256"],
            "recipe_content_digest": digest(json.loads(row["recipe_json"])), "captions_sha256": captions["sha256"],
            "hold_ids": [h["id"] for h in holds(db, row["id"])]}


def media_artifacts(row, directory):
    """Real full decode and current-frame extraction; never semantic review."""
    directory = Path(directory).resolve()
    directory.mkdir(parents=True, exist_ok=False)
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        raise LibraryError("Local ffmpeg and ffprobe required; hold instead of inventing checks")
    try:
        probe = subprocess.run([ffprobe, "-v", "error", "-show_streams", "-show_format", "-of", "json", row["local_video_path"]],
                               capture_output=True, text=True, timeout=60, check=True)
        info = json.loads(probe.stdout)
        video = next(s for s in info["streams"] if s["codec_type"] == "video")
        duration = float(info["format"]["duration"])
        if (video["width"], video["height"]) != (1080, 1920) or duration <= 0:
            raise LibraryError("Require actual 1080x1920 positive-duration render")
        if not any(s["codec_type"] == "audio" for s in info["streams"]):
            raise LibraryError("Rendered audio stream missing")
        subprocess.run([ffmpeg, "-v", "error", "-xerror", "-i", row["local_video_path"], "-f", "null", "-"],
                       capture_output=True, timeout=300, check=True)
        times = [0.0, round(duration / 4, 3), round(duration / 2, 3), round(duration * .75, 3), round(max(0, duration - .12), 3)]
        recipe = json.loads(row["recipe_json"])
        cut_start = float(recipe.get("start", 0))
        for transition in recipe.get("crop_schedule", recipe.get("profile", {}).get("crop_schedule", [])) or []:
            point = float(transition["start"]) - cut_start
            if 0 < point < duration:
                times.extend([max(0, point-.12), point, min(duration-.05, point+.12)])
        times.extend(row.get("_sample_times", []))
        if any(type(point) not in (int,float) or not 0 <= point < duration for point in times):
            raise LibraryError("Extra sample times must be inside the rendered clip")
        times = sorted(set(round(point, 3) for point in times))
        if len(times) > 100:
            raise LibraryError("Bounded inspection supports at most 100 declared frame samples")
        frames = []
        for index, point in enumerate(times):
            path = directory / f"frame-{index}.png"
            subprocess.run([ffmpeg, "-v", "error", "-ss", str(point), "-i", row["local_video_path"], "-frames:v", "1", str(path)],
                           capture_output=True, timeout=60, check=True)
            frames.append({**artifact(path), "time": point})
        report = {"render_sha256": row["sha256"], "version_id": row["version_id"], "full_decode": "pass",
                  "dimensions": [1080, 1920], "audio_present": True, "duration": duration,
                  "frames": frames, "semantic_review": "not_performed"}
        path = directory / "machine.json"
        path.write_text(_json(report), encoding="utf-8")
        return {**report, "artifact_manifest": artifact(path)}
    except (subprocess.SubprocessError, ValueError, KeyError, StopIteration) as exc:
        raise LibraryError("Actual media checks failed; hold candidate") from exc


def known_concerns(recipe):
    result = []
    for key, category in (("needs_caption_review", "captions"), ("needs_boundary_check", "boundary_check")):
        if recipe.get(key):
            result.append({"key": key, "category": category, "finding": "Saved recipe explicitly requires this check"})
    for key,category in (("zero_margin_tail", "boundary"), ("linguistic_ambiguity", "linguistic"), ("source_role_uncertain", "source_role"), ("material_factual_concern", "factual")):
        if recipe.get(key):
            result.append({"key": key, "category": category, "finding": recipe[key]})
    old = recipe.get("assistant_review_evidence") or {}
    for field, category in (("caption_issues", "linguistic"), ("native_camera_flags", "framing")):
        values = old.get(field, []) if isinstance(old, dict) else []
        for i, value in enumerate(values if isinstance(values, list) else [values]):
            if value:
                result.append({"key": f"{field}:{i}", "category": category, "finding": value})
    return result


def evidence_digest(evidence):
    # Bind actual authored content INCLUDING findings/artifact hashes; omit path noise only.
    def project(value):
        if isinstance(value, dict):
            return {k: project(v) for k, v in value.items() if k not in {"path", "generated_at", "independent_review", "inspection_receipt_artifact", "receipt_artifact"}}
        if isinstance(value, list):
            return [project(v) for v in value]
        return value
    return digest(project(evidence))


class AutomaticReviewStore(QueuePolicyStore):
    def _event(self, db, run_id, state, payload, now=None):
        db.execute("INSERT INTO automatic_run_events(run_id,state,payload_json,created_at) VALUES(?,?,?,?)",
                   (run_id, state, _json(payload), _stamp(now)))

    def _run(self, db, run_id, owner, now=None):
        run = db.execute("SELECT * FROM automatic_runs WHERE id=?", (run_id,)).fetchone()
        if not run:
            raise LibraryError("Unknown automatic review run")
        self._verify_account(db, run["account_id"], json.loads(run["roles_json"]).get("account_username"))
        ctl = control(db, run["account_id"])
        if not ctl or not ctl["enabled"] or ctl["policy_id"] != run["policy_id"]:
            raise LibraryError("Automatic policy disabled or changed")
        lease = db.execute("SELECT * FROM automatic_leases WHERE account_id=?", (run["account_id"],)).fetchone()
        if not lease or lease["run_id"] != run_id or lease["owner"] != owner or lease["state"] != "active":
            raise LibraryError("Run lease not owned/active; reconcile uncertain worker first")
        if _clock(lease["expires_at"]) <= _clock(now):
            raise LibraryError("Run lease expired; explicit recovery evidence required")
        if _review_day_bounds(now=now)[0] != run["local_day"]:
            raise LibraryError("Run crossed the local-day boundary; finish/reconcile before a new run")
        return dict(run)

    def _verify_account(self, db, account, expected_username=None):
        settings = self._store()._settings(db)
        live = db.execute("SELECT * FROM instagram_accounts WHERE id=? AND connected=1", (account,)).fetchone()
        if str(settings.get("active_account_id")) != str(account) or not live or live["username"] != settings["expected_username"] or (expected_username and live["username"] != expected_username):
            raise LibraryError("Prepared automatic-review account identity changed or disconnected")
        return live["username"]

    def begin(self, slot, roles, *, now=None):
        if slot not in {"morning", "afternoon", "evening", "activation"}:
            raise LibraryError("Unknown stock-run slot")
        roles_checked(roles)
        with self.db(write=True) as db:
            account = self._account(db)
            username = self._verify_account(db, account)
            roles = {**roles, "account_username": username}
            ctl = control(db, account)
            if not ctl or not ctl["enabled"]:
                raise LibraryError("Automatic policy is disabled")
            local_day = _review_day_bounds(now=now)[0]
            prior = db.execute("SELECT * FROM automatic_runs WHERE account_id=? AND local_day=? AND slot=? AND policy_id=?", (account, local_day, slot, ctl["policy_id"])).fetchone()
            if prior:
                if json.loads(prior["roles_json"]) != roles:
                    raise LibraryError("Run already bound to other actual roles; recover the original run")
                last = db.execute("SELECT state FROM automatic_run_events WHERE run_id=? ORDER BY id DESC LIMIT 1", (prior["id"],)).fetchone()
                if last and last[0] in {"complete", "incomplete"}:
                    return {**dict(prior), "already_finished": True, "state": last[0]}
                self._run(db, prior["id"], roles["coordinator"], now)
                return dict(prior)
            lease = db.execute("SELECT * FROM automatic_leases WHERE account_id=?", (account,)).fetchone()
            if lease and lease["state"] in {"active", "uncertain"}:
                raise LibraryError("Prior active/expired/uncertain run requires explicit reconciliation")
            run_id = secrets.token_hex(16)
            db.execute("INSERT INTO automatic_runs VALUES(?,?,?,?,?,?,?)", (run_id, account, local_day, slot, ctl["policy_id"], _json(roles), _stamp(now)))
            db.execute("INSERT INTO automatic_leases VALUES(?,?,?,?,'active') ON CONFLICT(account_id) DO UPDATE SET run_id=excluded.run_id,owner=excluded.owner,expires_at=excluded.expires_at,state=excluded.state",
                       (account, run_id, roles["coordinator"], _stamp(_clock(now) + timedelta(minutes=90))))
            self._event(db, run_id, "prepared", {"roles": roles, "inspection_performed": False}, now)
            return dict(db.execute("SELECT * FROM automatic_runs WHERE id=?", (run_id,)).fetchone())

    def preview(self, *, now=None, reel_ids=None):
        with self.db() as db:
            account = self._account(db)
            ranked = self._store()._ranked(db, account, raw_editorial=True)
            order = {r["id"]: i for i, r in enumerate(baseline(db, ranked))}
            rows = sorted(current_rows(db), key=lambda r: order.get(r["id"], r["id"]))
            candidates, excluded, held_candidates = [], [], []
            for row in rows:
                if reel_ids and row["id"] not in reel_ids:
                    continue
                reason = self._candidate_reason(db, row, account)
                if reason:
                    excluded.append({"reel_id": row["id"], "reason": reason})
                    continue
                recipe = json.loads(row["recipe_json"])
                try:
                    state = state_for(db, row)
                    work_item = {"reel_id": row["id"], "version_id": row["version_id"], "render_sha256": row["sha256"],
                        "question": row["question"], "prepared_state": state, "state_token": digest(state),
                        "render": artifact(row["local_video_path"]), "recipe": artifact(row["recipe_path"]),
                        "captions": artifact(row["captions_path"]), "source_context": recipe.get("transcript", recipe.get("source_transcript")),
                        "needs_dominant_revision": recipe.get("question_layout", "legacy-single-v1") != "dominant-v1",
                        "holds": holds(db, row["id"]), "known_concerns": known_concerns(recipe), "inspection_performed": False}
                    if work_item["holds"]:
                        held_candidates.append(work_item)
                    else:
                        candidates.append(work_item)
                except LibraryError as exc:
                    excluded.append({"reel_id": row["id"], "reason": str(exc)})
            return {"dry_run": True, "inspection_performed": False, "candidates": candidates[:10], "held_candidates": held_candidates, "excluded": excluded,
                    "ready_cover": ready_cover(db, account, now), "policy": PARAMETERS}

    def _candidate_reason(self, db, row, account):
        if row["status"] in {"blocked", "archived", "published", "approved"}:
            return "Existing manual veto/published/approved status: " + row["status"]
        # ANY account/job state is a veto on migration/automatic approval.
        if db.execute("SELECT 1 FROM instagram_jobs WHERE reel_id=?", (row["id"],)).fetchone():
            return "Already has a publication job (including failed/uncertain)"
        recipe = json.loads(row["recipe_json"])
        if any(not isinstance(recipe.get(field),str) or not recipe[field].strip() for field in ("credit","speaker_name")):
            return "Speaker/source/date credit needs inspection and complete metadata"
        return valid_render(db, row, approval=False)

    def prepare(self, run_id, owner, output_dir, *, reel_ids=None, sample_times=None, now=None):
        # Do slow decode/extraction outside SQLite's write lock. The final token
        # check below rejects concurrent edits while these artifacts were produced.
        preview = self.preview(now=now, reel_ids=reel_ids)
        directory = Path(output_dir).resolve()
        directory.mkdir(parents=True, exist_ok=False)
        with self.db() as db:
            self._run(db, run_id, owner, now)
            rows = {r["id"]: r for r in current_rows(db)}
        prepared = []
        for item in preview["candidates"]:
            if item["needs_dominant_revision"] or item["holds"]:
                item["preparation_hold"] = "Dominant render or explicit hold resolution needed before inspection application"
                prepared.append(item)
                continue
            with self.db() as db:
                prior = db.execute("SELECT payload_json FROM automatic_preparations WHERE run_id=? AND reel_id=?", (run_id, item["reel_id"])).fetchone()
            if prior:
                prepared.append(json.loads(prior[0]))
                continue
            with self.db(write=True) as db:
                self._run(db, run_id, owner, now)
                attempted = db.execute("SELECT 1 FROM automatic_attempts WHERE run_id=? AND reel_id=?", (run_id, item["reel_id"])).fetchone()
                if not attempted and db.execute("SELECT count(*) FROM automatic_attempts WHERE run_id=?", (run_id,)).fetchone()[0] >= 10:
                    raise LibraryError("Run attempt budget reached")
                db.execute("INSERT OR IGNORE INTO automatic_attempts(run_id,reel_id,created_at) VALUES(?,?,?)", (run_id, item["reel_id"], _stamp(now)))
            try:
                rows[item["reel_id"]]["_sample_times"] = sample_times or []
                machine = media_artifacts(rows[item["reel_id"]], directory / str(item["reel_id"]))
            except LibraryError as exc:
                with self.db(write=True) as db:
                    self._event(db, run_id, "inspection_failed", {"reel_id": item["reel_id"], "reason": str(exc)}, now)
                    db.execute("INSERT INTO automatic_hold_events(reel_id,version_id,action,actor,reason,evidence_json,created_at) VALUES(?,?,'hold','machine-preparation',?,?,?)",
                               (item["reel_id"], item["version_id"], str(exc), _json({"run_id": run_id}), _stamp(now)))
                prepared.append({**item, "preparation_hold": str(exc)})
                continue
            payload = {**item, "run_id": run_id, "policy_version": QUALITY_VERSION, "machine": machine,
                       "evidence_template": self.template(item, run_id, machine)}
            with self.db(write=True) as db:
                run = self._run(db, run_id, owner, now)
                current_row = next(r for r in current_rows(db) if r["id"] == item["reel_id"])
                if self._candidate_reason(db, current_row, run["account_id"]) or digest(state_for(db, current_row)) != item["state_token"]:
                    raise LibraryError("Candidate changed during preparation")
                db.execute("INSERT OR IGNORE INTO automatic_preparations(run_id,reel_id,version_id,digest,payload_json,created_at) VALUES(?,?,?,?,?,?)",
                           (run_id, item["reel_id"], item["version_id"], digest(payload["prepared_state"]), _json(payload), _stamp(now)))
                self._event(db, run_id, "inspecting", {"reel_id": item["reel_id"], "inspection_performed": False}, now)
            prepared.append(payload)
        result = {"run_id": run_id, "preparations": prepared, "held_candidates": preview["held_candidates"], "excluded": preview["excluded"], "inspection_performed": False}
        (directory / "preparations.json").write_text(_json(result), encoding="utf-8")
        return result

    @staticmethod
    def template(item, run_id, machine):
        return {"policy_version": QUALITY_VERSION, "run_id": run_id, "reel_id": item["reel_id"], "version_id": item["version_id"],
            "render_sha256": item["render_sha256"], "prepared_state": item["prepared_state"], "machine": machine,
            "visual": {"status": "unreviewed", "actual_frame_paths_and_hashes": [], "sample_times": [], "findings": ""},
            "meaning": {"status": "unreviewed", "original_question_evidence": "", "retained_context": "", "qualifications": [], "answer_and_ending_assessment": ""},
            "captions": {"status": "unreviewed", "all_retained_cues_checked": False, "artifact": item["captions"], "cached_transcript_provenance": "", "disagreements": []},
            "audio": {"assessment": "unreviewed", "full_audio_audition": False, "targeted_audition": [], "alignment_artifact": None, "unresolved": []},
            "factual_verification": {"performed": False, "limits": "", "material_unresolved": []},
            "source_context_artifacts": [], "credit_assessment": "", "source_role_assessment": "", "boundary_assessment": "",
            "known_concerns": item.get("known_concerns", []), "resolved_concerns": [],
            "unresolved_holds": [], "inspection_actor": "", "decision": "hold", "hold_reason": ""}

    def _validate_evidence(self, evidence, review, prepared, roles):
        inspection_receipt = check_artifact(evidence.get("inspection_receipt_artifact"))
        review_receipt = check_artifact(review.get("receipt_artifact"))
        actual_inspection = json.loads(Path(inspection_receipt["path"]).read_text())
        actual_review = json.loads(Path(review_receipt["path"]).read_text())
        if evidence_digest(actual_inspection) != evidence_digest(evidence) or actual_inspection.get("inspection_actor") != roles["inspection"]:
            raise LibraryError("Actual separately authored inspection receipt differs")
        if evidence_digest(actual_review) != evidence_digest(review) or actual_review.get("actor") != roles["review"]:
            raise LibraryError("Actual separately authored independent review receipt differs")
        if evidence.get("policy_version") != QUALITY_VERSION:
            raise LibraryError("Evidence policy/version mismatch")
        for field in ("run_id", "reel_id", "version_id", "render_sha256", "prepared_state"):
            if evidence.get(field) != prepared.get(field):
                raise LibraryError("Evidence differs from immutable preparation: " + field)
        if evidence.get("inspection_actor") != roles["inspection"] or review.get("actor") != roles["review"]:
            raise LibraryError("Evidence requires the registered actual inspector and different reviewer")
        if review.get("evidence_digest") != evidence_digest(evidence) or review.get("run_id") != evidence["run_id"] or review.get("verdict") != "approved":
            raise LibraryError("Independent review does not approve this exact evidence digest/run")
        require_text(review.get("findings"), "independent review")
        # Independent receipt must name every inspected artifact digest; an inline pass is insufficient.
        reviewed_hashes = set(review.get("reviewed_artifact_sha256", []))
        if not reviewed_hashes:
            raise LibraryError("Independent reviewer must bind actual reviewed artifacts")
        decision = evidence.get("decision")
        if decision == "hold":
            require_text(evidence.get("hold_reason"), "hold reason")
            return
        if decision != "approve":
            raise LibraryError("Evidence decision must be approve or hold")
        if evidence.get("unresolved_holds"):
            raise LibraryError("Unresolved holds cannot approve")
        machine = evidence.get("machine", {})
        if machine != prepared.get("machine") or machine.get("full_decode") != "pass" or machine.get("dimensions") != [1080, 1920] or machine.get("audio_present") is not True:
            raise LibraryError("Require actual bound full-decode machine artifacts")
        used = [check_artifact(machine.get("artifact_manifest"))]
        visual = evidence.get("visual", {})
        if visual.get("status") != "pass":
            raise LibraryError("Actual visual inspection required")
        require_text(visual.get("findings"), "visual: question/captions/face/crop/credits/transitions")
        actual = visual.get("actual_frame_paths_and_hashes", [])
        expected = machine.get("frames", [])
        if len(actual) < 5 or {r.get("sha256") for r in actual} != {r["sha256"] for r in expected} or visual.get("sample_times") != [r["time"] for r in expected]:
            raise LibraryError("Inspect all declared baseline and known-transition/issue frames")
        used.extend(check_artifact(r) for r in actual)
        meaning = evidence.get("meaning", {})
        if meaning.get("status") != "pass":
            raise LibraryError("Actual source/meaning inspection required")
        for field in ("original_question_evidence", "retained_context", "answer_and_ending_assessment"):
            require_text(meaning.get(field), field)
        for field in ("credit_assessment", "source_role_assessment", "boundary_assessment"):
            require_text(evidence.get(field), field)
        contexts = evidence.get("source_context_artifacts", [])
        if not contexts:
            raise LibraryError("Actual cached original question/before/after context artifact required")
        used.extend(check_artifact(r) for r in contexts)
        captions = evidence.get("captions", {})
        if captions.get("status") != "pass" or captions.get("all_retained_cues_checked") is not True or captions.get("disagreements"):
            raise LibraryError("Check every retained caption; resolve disagreements")
        cap = check_artifact(captions.get("artifact"))
        if cap["sha256"] != evidence["prepared_state"]["captions_sha256"]:
            raise LibraryError("Captions not bound to current version")
        used.append(cap)
        require_text(captions.get("cached_transcript_provenance"), "cached transcript provenance")
        audio = evidence.get("audio", {})
        if audio.get("assessment") not in {"caption_and_alignment_only", "targeted_audition", "full_audition"} or audio.get("unresolved"):
            raise LibraryError("Honest audio assessment and resolved linguistic/boundary concerns required")
        if audio.get("assessment") == "caption_and_alignment_only" and audio.get("full_audio_audition") is not False:
            raise LibraryError("Caption/alignment-only cannot claim full audio audition")
        used.append(check_artifact(audio.get("alignment_artifact")))
        for record in audio.get("targeted_audition", []):
            require_text(record.get("findings"), "targeted audio findings")
            region = record.get("render_range")
            if record.get("render_sha256") != evidence["render_sha256"] or not isinstance(region,list) or len(region)!=2 or not all(type(v) in (int,float) for v in region) or not 0 <= region[0] < region[1] <= machine["duration"]:
                raise LibraryError("Targeted audition must bind actual current render and inspected time range")
            checked_audio = check_artifact(record.get("artifact"))
            if checked_audio["sha256"] != evidence["render_sha256"]:
                raise LibraryError("Targeted audition references current rendered MP4 with a time range; unrelated audio cannot clear concerns")
            used.append(checked_audio)
        if audio.get("assessment") == "targeted_audition" and not audio.get("targeted_audition"):
            raise LibraryError("Actual targeted audition artifact/findings required")
        if audio.get("assessment") == "full_audition":
            if audio.get("full_audio_audition") is not True:
                raise LibraryError("Full audition requires explicit actual claim")
            full = check_artifact(audio.get("audition_artifact"))
            if full["sha256"] != evidence["render_sha256"]:
                raise LibraryError("Full audition must bind the current rendered MP4")
            used.append(full)
        expected_concerns = prepared.get("known_concerns", [])
        if evidence.get("known_concerns", []) != expected_concerns:
            raise LibraryError("Saved caption/boundary/camera concerns cannot be omitted")
        resolved = {r.get("key"): r for r in evidence.get("resolved_concerns", [])}
        for concern in expected_concerns:
            resolution = resolved.get(concern["key"], {})
            require_text(resolution.get("findings"), "specific known-concern resolution: " + concern["key"])
            if resolution.get("status") != "resolved" or not resolution.get("artifacts"):
                raise LibraryError("Known concern remains held without actual resolving evidence")
            if concern["category"] == "boundary_check" and audio.get("assessment") == "caption_and_alignment_only":
                margin = resolution.get("positive_margin_seconds")
                if resolution.get("method") != "source_context_positive_margin" or type(margin) not in (int,float) or not 0 < margin < 60 or resolution.get("timing_basis") not in {"source_caption_cue", "cached_word_alignment"}:
                    raise LibraryError("Generic boundary check requires specific positive-margin source-context evidence; zero/uncertain tail stays held")
            if concern["category"] in {"linguistic", "boundary"} and audio.get("assessment") == "caption_and_alignment_only":
                raise LibraryError("Known word/boundary ambiguity requires actual targeted audio resolution")
            used.extend(check_artifact(r) for r in resolution["artifacts"])
        factual = evidence.get("factual_verification", {})
        require_text(factual.get("limits"), "factual verification limits")
        if factual.get("material_unresolved"):
            raise LibraryError("Material factual/context concerns remain held")
        if not {r["sha256"] for r in used}.issubset(reviewed_hashes):
            raise LibraryError("Independent reviewer has not reviewed every bound artifact")

    def apply(self, evidence, review, *, run_id, owner, expected_state, now=None):
        # Independent receipt is a SEPARATE actual worker-authored artifact supplied
        # by the trusted coordinator. It is not an authentication mechanism for untrusted clients.
        if evidence.get("run_id") != run_id:
            raise LibraryError("Evidence run differs")
        with self.db(write=True) as db:
            prior = db.execute("SELECT * FROM automatic_evidence WHERE run_id=? AND reel_id=?", (run_id, evidence.get("reel_id"))).fetchone()
            semantic_digest = digest({"evidence": evidence_digest(evidence), "review": evidence_digest(review)})
            if prior:
                if prior["digest"] != semantic_digest:
                    raise LibraryError("Conflicting evidence for already applied run/candidate")
                return {"idempotent": True, "evidence_id": prior["id"], "decision": prior["decision"], "review_event_id": prior["review_event_id"]}
            run = self._run(db, run_id, owner, now)
            roles = roles_checked(json.loads(run["roles_json"]))
            prep_row = db.execute("SELECT * FROM automatic_preparations WHERE run_id=? AND reel_id=?", (run_id, evidence.get("reel_id"))).fetchone()
            if not prep_row:
                raise LibraryError("Missing immutable preparation/attempt")
            prepared = json.loads(prep_row["payload_json"])
            if expected_state != prepared["state_token"]:
                raise LibraryError("Expected state token differs")
            self._validate_evidence(evidence, review, prepared, roles)
            row = next((r for r in current_rows(db) if r["id"] == evidence["reel_id"]), None)
            if not row or self._candidate_reason(db, row, run["account_id"]) or digest(state_for(db, row)) != expected_state:
                raise LibraryError("Current version/file/rights/review/status/jobs changed after preparation")
            if json.loads(row["recipe_json"]).get("question_layout") != "dominant-v1":
                raise LibraryError("New automatic approvals require actual dominant-v1 render")
            if holds(db, row["id"]):
                raise LibraryError("Existing explicit holds survive retries and revisions")
            decision = evidence["decision"]
            if decision == "approve":
                beginning, ending = _review_day_bounds(now=now)[1:]
                run_approvals = db.execute("SELECT count(*) FROM automatic_evidence WHERE run_id=? AND decision='approve'", (run_id,)).fetchone()[0]
                day_approvals = db.execute("SELECT count(*) FROM automatic_evidence e JOIN automatic_runs r ON r.id=e.run_id WHERE r.account_id=? AND e.decision='approve' AND e.created_at>=? AND e.created_at<?", (run["account_id"], beginning, ending)).fetchone()[0]
                if run_approvals >= 5 or day_approvals >= 10 or ready_cover(db, run["account_id"], now)["total"] >= 10:
                    raise LibraryError("Automatic approval budget/target reached")
            stamp = _stamp(now)
            review_decision = "approved" if decision == "approve" else "reviewed"
            note = "Automatic actual-inspection policy " + QUALITY_VERSION + "; inspector " + roles["inspection"] + "; independent reviewer " + roles["review"] + ". "
            note += evidence.get("hold_reason") or evidence["visual"]["findings"]
            event_id = db.execute("INSERT INTO reel_review_events(reel_id,version_id,sha256,actor,decision,note,reviewed_at) VALUES(?,?,?,'assistant',?,?,?)",
                                 (row["id"], row["version_id"], row["sha256"], review_decision, note, stamp)).lastrowid
            db.execute("UPDATE reels SET status=?,updated_at=? WHERE id=?", (review_decision, stamp, row["id"]))
            if decision == "approve":
                db.execute("INSERT INTO instagram_version_approvals(reel_id,version_id,sha256,approved_at) VALUES(?,?,?,?) ON CONFLICT(reel_id) DO UPDATE SET version_id=excluded.version_id,sha256=excluded.sha256,approved_at=excluded.approved_at",
                           (row["id"], row["version_id"], row["sha256"], stamp))
            else:
                db.execute("DELETE FROM instagram_version_approvals WHERE reel_id=?", (row["id"],))
                db.execute("INSERT INTO automatic_hold_events(reel_id,version_id,action,actor,reason,evidence_json,created_at) VALUES(?,?,'hold',?,?,?,?)",
                           (row["id"], row["version_id"], roles["inspection"], evidence["hold_reason"], _json({"run_id": run_id, "evidence_digest": semantic_digest}), stamp))
            evidence_id = db.execute("INSERT INTO automatic_evidence(run_id,reel_id,version_id,digest,decision,review_event_id,payload_json,created_at) VALUES(?,?,?,?,?,?,?,?)",
                (run_id, row["id"], row["version_id"], semantic_digest, decision, event_id, _json({"evidence": evidence, "independent_review": review}), stamp)).lastrowid
            # Approval and exact-current readiness plan are one transaction.
            active_model = db.execute("SELECT m.payload_json FROM automatic_control c JOIN approved_queue_plans p ON p.id=c.plan_id JOIN approved_queue_models m ON m.id=p.model_id WHERE c.account_id=?", (run["account_id"],)).fetchone()
            ranked = self._rank(db, run["account_id"], now, persist=True, frozen_model=json.loads(active_model[0]) if active_model else neutral_model())
            self._event(db, run_id, "reviewing", {"evidence_id": evidence_id, "decision": decision, "plan_id": ranked["plan_id"]}, now)
            return {"evidence_id": evidence_id, "decision": decision, "review_event_id": event_id, "plan_id": ranked["plan_id"], "ready_cover": ready_cover(db, run["account_id"], now)}

    def finish(self, run_id, owner, state="complete", *, findings, now=None):
        if state not in {"complete", "incomplete", "uncertain"}:
            raise LibraryError("Invalid run finish state")
        require_text(findings, "run outcome")
        with self.db(write=True) as db:
            run = db.execute("SELECT * FROM automatic_runs WHERE id=?", (run_id,)).fetchone()
            if not run:
                raise LibraryError("Unknown run")
            lease = db.execute("SELECT * FROM automatic_leases WHERE account_id=?", (run["account_id"],)).fetchone()
            if not lease or lease["owner"] != owner or lease["run_id"] != run_id:
                raise LibraryError("Run lease differs; reconcile actual owner")
            self._event(db, run_id, state, {"findings": findings}, now)
            db.execute("UPDATE automatic_leases SET state=? WHERE account_id=?", (state, run["account_id"]))
        return {"run_id": run_id, "state": state}

    def recover(self, run_id, owner, *, receipt, now=None):
        """Explicit reconciliation, never automatic timeout stealing or a new run."""
        checked = check_artifact(receipt)
        payload = json.loads(Path(checked["path"]).read_text())
        if payload.get("run_id") != run_id or payload.get("owner") != owner or payload.get("workers_stopped_or_reconciled") is not True:
            raise LibraryError("Recovery receipt must verify actual worker state")
        require_text(payload.get("findings"), "lease recovery evidence")
        with self.db(write=True) as db:
            run = db.execute("SELECT * FROM automatic_runs WHERE id=?", (run_id,)).fetchone()
            if not run or _review_day_bounds(now=now)[0] != run["local_day"]:
                raise LibraryError("Cannot resume a prior-local-day run; finish it as incomplete")
            if json.loads(run["roles_json"])["coordinator"] != owner:
                raise LibraryError("Recovery owner differs from actual coordinator")
            changed = db.execute("UPDATE automatic_leases SET state='active',expires_at=? WHERE run_id=? AND owner=? AND state IN ('active','uncertain')",
                       (_stamp(_clock(now) + timedelta(minutes=90)), run_id, owner)).rowcount
            if changed != 1:
                raise LibraryError("Stale recovery cannot replace another/finished run lease")
            self._event(db, run_id, "recovered", {"receipt": checked}, now)
        return {"run_id": run_id, "state": "recovered"}

    def import_dominant_revision(self, reel_id, recipe_path, *, expected_state, actor, now=None):
        """CAS import after qa revise --no-library; visual-only, unassigned drafts.

        Encoding may run without a lock. This final short transaction rechecks the
        original state and prevents invalidating a concurrent manual approval/job.
        """
        require_text(actor, "actual migration actor")
        path = Path(recipe_path).expanduser().resolve()
        revised = json.loads(path.read_text())
        if revised.get("question_layout") != "dominant-v1":
            raise LibraryError("Migration must produce dominant-v1")
        output = Path(revised.get("output_video_path", "")).expanduser().resolve()
        new_hash = artifact(output)["sha256"]
        if revised.get("output_sha256") != new_hash:
            raise LibraryError("Revised render fingerprint differs")
        captions = path.parent / "captions.srt"
        check_artifact(artifact(captions))
        with self.db(write=True) as db:
            account = self._account(db)
            self._verify_account(db, account)
            if not enabled(db, account):
                raise LibraryError("Automatic policy disabled")
            row = next((r for r in current_rows(db) if r["id"] == reel_id), None)
            if not row or self._candidate_reason(db, row, account) or digest(state_for(db, row)) != expected_state:
                raise LibraryError("Original draft changed/approved/assigned while revision encoded; import skipped")
            original = json.loads(row["recipe_json"])
            if str(Path(revised.get("revision_of", "")).resolve()) != row["recipe_path"]:
                raise LibraryError("Revision must name the exact original recipe")
            for field in ("source_url", "start", "end", "question", "crop", "crop_schedule", "speaker_name", "credit", "highlight_phrase", "rights", "source_sha256", "subtitle_corrections"):
                if revised.get(field) != original.get(field):
                    raise LibraryError("Visual-only migration changed source/editorial inputs: " + field)
            if not row.get("captions_path") or artifact(row["captions_path"])["sha256"] != artifact(captions)["sha256"]:
                raise LibraryError("Typography-only migration changed retained captions")
            for field in ("transcript_path", "video_path"):
                if not original.get(field) or not revised.get(field):
                    raise LibraryError("Cached source and transcript are required; no rediscovery/ASR")
                if field == "transcript_path":
                    if digest(json.loads(Path(original[field]).read_text())) != digest(json.loads(Path(revised[field]).read_text())):
                        raise LibraryError("Visual-only migration changed cached transcript content")
                elif artifact(original[field])["sha256"] != artifact(revised[field])["sha256"]:
                    raise LibraryError("Visual-only migration changed source footage")
            if new_hash == row["sha256"]:
                raise LibraryError("Revision has no new render identity")
            stamp = _stamp(now)
            version = db.execute("INSERT INTO versions(reel_id,revision_of_id,question,local_video_path,recipe_path,captions_path,sha256,recipe_json,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (reel_id, row["version_id"], row["question"], str(output), str(path), str(captions), new_hash, _json(revised), stamp)).lastrowid
            db.execute("UPDATE reels SET updated_at=? WHERE id=?", (stamp, reel_id))
            db.execute("DELETE FROM instagram_version_approvals WHERE reel_id=?", (reel_id,))
            db.execute("INSERT INTO automatic_revision_events(reel_id,previous_version_id,version_id,actor,state_digest,payload_json,created_at) VALUES(?,?,?,?,?,?,?)",
                (reel_id, row["version_id"], version, actor, expected_state, _json({"recipe": artifact(path), "render": artifact(output), "method": "cached qa revise --no-library; dominant-only"}), stamp))
            return {"reel_id": reel_id, "version_id": version, "previous_version_id": row["version_id"], "new_review_required": True}

    def record_hold(self, reel_id, *, category, reason, actor, evidence, now=None):
        if category not in {"header", "framing", "captions", "linguistic", "boundary", "context", "source_role", "factual"}:
            raise LibraryError("Explicit hold category required")
        require_text(reason, "hold findings")
        require_text(actor, "actual hold actor")
        checked = check_artifact(evidence)
        with self.db(write=True) as db:
            row = next((r for r in current_rows(db) if r["id"] == reel_id), None)
            if not row:
                raise LibraryError("Unknown held Reel")
            held = db.execute("INSERT INTO automatic_hold_events(reel_id,version_id,action,actor,reason,evidence_json,created_at) VALUES(?,?,'hold',?,?,?,?)",
                (reel_id, row["version_id"], actor, reason, _json({"category": category, "artifact": checked}), _stamp(now))).lastrowid
        return {"hold_id": held, "reel_id": reel_id}

    def resolve_hold(self, hold_id, *, receipt, now=None):
        """Explicit authorized resolution; no render retry can silently clear holds."""
        checked = check_artifact(receipt)
        payload = json.loads(Path(checked["path"]).read_text())
        require_text(payload.get("authorization"), "accepted resolution authority")
        require_text(payload.get("findings"), "hold resolution findings")
        if payload.get("hold_id") != hold_id or payload.get("inspection_actor") == payload.get("review_actor"):
            raise LibraryError("Resolution must bind hold and distinct actual inspection/review actors")
        for role in ("inspection_actor", "review_actor"):
            if not re.fullmatch(r"/root/[a-z0-9_/]+", str(payload.get(role, ""))):
                raise LibraryError("Actual resolution role required")
        if not payload.get("artifacts"):
            raise LibraryError("Actual resolving artifacts required")
        for record in payload["artifacts"]:
            check_artifact(record)
        with self.db(write=True) as db:
            hold = db.execute("SELECT * FROM automatic_hold_events WHERE id=? AND action='hold'", (hold_id,)).fetchone()
            if not hold:
                raise LibraryError("Unknown hold")
            row = next(r for r in current_rows(db) if r["id"] == hold["reel_id"])
            if (payload.get("version_id"), payload.get("render_sha256")) != (row["version_id"], row["sha256"]):
                raise LibraryError("Hold resolution must inspect exact current render")
            if row["status"] in {"blocked", "archived", "published"} or db.execute("SELECT 1 FROM instagram_jobs WHERE reel_id=?", (row["id"],)).fetchone():
                raise LibraryError("Manual veto/job survives resolution")
            category = payload.get("hold_category")
            original_category = json.loads(hold["evidence_json"]).get("category")
            if original_category in {"header", "framing", "captions", "linguistic", "boundary", "context", "source_role", "factual"} and category != original_category:
                raise LibraryError("Existing explicit hold category cannot be relabelled")
            if category not in {"header", "framing", "captions", "linguistic", "boundary", "context", "source_role", "factual"}:
                raise LibraryError("Independent resolution must explicitly classify the original hold; no free-text substring inference")
            # Category is an actual independent-review assessment of the saved
            # hold, bound to its entire original record and the current render.
            independent = check_artifact(payload.get("independent_review_receipt"))
            verdict = json.loads(Path(independent["path"]).read_text())
            if verdict.get("actor") != payload["review_actor"] or verdict.get("hold_id") != hold_id or verdict.get("hold_digest") != digest(dict(hold)) or verdict.get("resolution_digest") != evidence_digest({k:v for k,v in payload.items() if k != "independent_review_receipt"}) or verdict.get("verdict") != "approved":
                raise LibraryError("Independent reviewer must approve the exact classified hold resolution")
            targeted = payload.get("targeted_resolving_evidence", [])
            if category in {"linguistic", "boundary", "captions", "context", "source_role", "factual"} and not targeted:
                raise LibraryError("Ambiguity requires actual targeted resolving evidence")
            for record in targeted:
                require_text(record.get("findings"), "specific targeted resolving findings")
                if record.get("kind") not in {"targeted_audio_audition", "source_context_review", "caption_correction_review", "external_fact_check"}:
                    raise LibraryError("Targeted evidence kind is required")
                if category in {"linguistic", "boundary"} and record["kind"] != "targeted_audio_audition":
                    raise LibraryError("Word/tail ambiguity requires actual targeted audio findings")
                region = record.get("source_range")
                if not isinstance(region, list) or len(region) != 2 or not all(type(v) in (int,float) for v in region) or not 0 <= region[0] < region[1]:
                    raise LibraryError("Targeted evidence requires a real source time range")
                if record.get("render_sha256") != row["sha256"]:
                    raise LibraryError("Targeted resolution must bind current render")
                checked_target = check_artifact(record.get("artifact"))
                if record["kind"] == "targeted_audio_audition" and Path(checked_target["path"]).suffix.lower() not in {".wav", ".mp3", ".m4a", ".mp4", ".flac"}:
                    raise LibraryError("Targeted audition requires actual playable audio/video artifact")
                if record["kind"] == "targeted_audio_audition" and checked_target["sha256"] != row["sha256"]:
                    recipe = json.loads(row["recipe_json"])
                    parent_sha = recipe.get("source_sha256")
                    parent_path = recipe.get("video_path") or recipe.get("source_path")
                    if not parent_sha or not parent_path or record.get("parent_source_sha256") != parent_sha or checked_target["sha256"] != parent_sha or artifact(parent_path)["sha256"] != parent_sha:
                        raise LibraryError("Targeted hold audio must be actual current render or verified cached parent source; declared render hash alone is insufficient")
                    if region[1] < recipe["start"] or region[0] > recipe["end"]:
                        raise LibraryError("Targeted source audition range does not overlap the held answer")
            db.execute("INSERT OR IGNORE INTO automatic_hold_events(reel_id,version_id,action,resolves_id,actor,reason,evidence_json,created_at) VALUES(?,?,'resolve',?,?,?,?,?)",
                       (row["id"], row["version_id"], hold_id, payload["review_actor"], payload["findings"], _json({"receipt": checked}), _stamp(now)))
        return {"hold_id": hold_id, "resolved": True}
