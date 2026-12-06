
"""Run the authorized Experiment 003 factorial comparison using existing HIKARI services."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from threading import Event, Lock

from fixed_science import evidence_bundle, read, requirement_case, scientific_submission, write
from hikari.adaptation.iterative import (
    DevelopmentEvaluation, IterativeAdaptationLimits, IterativePackageAdapter,
    ObjectiveRepairRequirements, SelectionCriteria,
)
from hikari.adaptation.scientific_refinement import (
    ScientificDevelopmentReceipt, ScientificOutcomeVector, ScientificRefinementContract,
    development_feedback_from_review,
)
from hikari.backends.base import ReasoningBackend
from hikari.backends.codex_cli import CodexCliBackend, CodexCliConfig
from hikari.core.processes import run_process
from hikari.core.capability_registry import CapabilityStatus, default_capability_registry
from hikari.core.contracts import ReasoningResult, ValidationReport
from hikari.demonstrations.models import DatasetPartition
from hikari.evaluation.metrics import EvaluationMetrics
from hikari.evaluation.scientific_review import (
    IndependentScientificEvaluator, ScientificReviewContext, SealedDiagnosis, SealedJudgment,
    SealedReconstruction,
)
from hikari.evaluation.study import canonical_digest
from hikari.persistence.database import Database
from hikari.projects.lifecycle import PackageLifecycleRegistry
from hikari.projects.loader import load_project_package, package_digest
from hikari.transformations.formula_models import ScientificFormula
from hikari.workbench.shared import codex_backend


REPO = Path(__file__).resolve().parents[3]
DRIVERS = Path(__file__).resolve().parent
KEYS = tuple(f"t{arm}-r{rep:02}" for rep in range(1,4) for arm in (1,2))
TERMINAL = {"completed", "failed", "not_executed"}
MODEL = "gpt-6.2-sol"
RATE = re.compile(r"insufficient_quota|usage limit|quota exceeded|rate limit exceeded|billing hard limit", re.I)


def utc():
    return datetime.now(timezone.utc).isoformat()


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def atomic(path, value):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n")
    temporary.replace(path)


def frozen_schedule(development, holdout):
    dev = [row["task"]["task_id"] for row in development]
    test = [row["task"]["task_id"] for row in holdout]
    if len(set(dev))!=4 or len(set(test))!=6 or set(dev)&set(test):
        raise ValueError("The authorized experiment needs four development and six disjoint independent test cases.")
    return {
        **{f"{stage}/{key}/{case}":{"phase":stage,"arm":key,"task_id":case,"state":"scheduled"}
           for stage in ("dev-baseline","dev-revision") for key in KEYS for case in dev},
        **{f"holdout/t{arm}-r{rep:02}/{case}":{"phase":"holdout","arm":f"t{arm}-r{rep:02}","task_id":case,"state":"scheduled"}
           for rep in range(1,4) for arm in range(1,5) for case in test},
    }


def freeze(archive, context_path):
    protocol = archive/"protocol"
    private = archive/"restricted"
    head = subprocess.check_output(("git","-C",str(REPO),"rev-parse","HEAD"),text=True).strip()
    if subprocess.check_output(("git","-C",str(REPO),"status","--porcelain"),text=True):
        raise ValueError("Freeze only a committed implementation in a clean worktree.")
    approved = read(protocol/"verification-gate.json")
    if approved.get("state")!="passed":
        raise ValueError("The runtime and reviewer verification gate must pass before the primary freeze.")
    for relative, expected in approved["receipts"].items():
        if digest(archive/relative)!=expected:
            raise ValueError(f"Verification receipt changed at {relative}.")
    if (protocol/"frozen-manifest.json").exists():
        raise ValueError("This experiment archive already has an immutable freeze.")
    target = protocol/"reviewer-context.json"
    incoming = ScientificReviewContext.model_validate_json(context_path.read_bytes())
    if target.exists():
        if target.read_bytes()!=context_path.read_bytes():
            raise ValueError("A previous freeze has different reviewer context bytes.")
    else:
        shutil.copyfile(context_path,target)
    roster = frozen_schedule(read(private/"development-cases.json"),read(private/"holdout-cases.json"))
    authority=read(protocol/"common-authority.json")["scientific_task_brief"]["scientific_requirements"]
    formula=ScientificFormula.model_validate(read(protocol/"formula-authority.json")[0])
    for partition in ("development","holdout"):
        for row in read(private/f"{partition}-cases.json"):
            if row["partition"]!=partition:
                raise ValueError("A case is assigned to the wrong frozen partition.")
            requirement_case(row,authority,formula)
    resources = read(protocol/"authorized-resources.json")
    if len(roster)!=resources["maximum_primary_scientific_execution_cells"] or len(roster)!=120:
        raise ValueError("Execution schedule does not exactly match the authorized primary design.")
    pinned = [protocol/name for name in ("common-authority.json","formula-authority.json","reviewer-context.json",
                                         "authorized-resources.json","partition-audit.json","verification-gate.json")]
    pinned.extend(private/name for name in ("development-cases.json","holdout-cases.json"))
    for folder in ("training-inputs","training-tools","initialization-driver"):
        pinned.extend(path for path in (private/folder).rglob("*") if path.is_file())
    software = sha256(subprocess.check_output(("git","-C",str(REPO),"archive",head,"src/hikari"))).hexdigest()
    write(protocol/"frozen-manifest.json",{
        "experiment_id":"oasis-experiment-003","freeze_date_utc":utc(),"hikari_commit":head,
        "software_content_sha256":software,"codex_version":subprocess.check_output(["codex","--version"],text=True).strip(),
        "model":MODEL,"review_context_digest":incoming.digest,"resources":resources,
        "file_digests":{path.relative_to(archive).as_posix():digest(path) for path in pinned},
        "initialization_keys":list(KEYS),"cells":roster,
        "scientific_release":"Experimental supervised drafts. AI-assisted dispositions remain subject to human adjudication.",
        "isolation":"Dedicated OS-denied evaluator custody during scientific execution; held-out cases unavailable to initialization and development.",
        "paired_initialization":"T1/T3 and T2/T4 originate from the same sealed initial package per replicate. Identical frozen test candidates within a pair share the exact empirical receipt.",
        "selection":"One bounded scientific candidate per executable initial replicate. Use eligible development-only feedback, retain incumbent unless empirically admissible and superior. Preserve alternatives and rejected candidates.",
    })
    for path in [*pinned,protocol/"frozen-manifest.json"]:
        path.chmod(0o400)


class RecordedReviewBackend(ReasoningBackend):
    def __init__(self, study, directory, *, learner=False):
        self.study = study
        self.directory = directory
        if learner:
            self.backend = CodexCliBackend(CodexCliConfig(
                executable=shutil.which("codex") or "codex", scratch_root=directory/"codex-scratch",
                timeout_seconds=135, external_transfer_authorized=True, model=MODEL,
                backend_version=study.frozen["codex_version"],
            ), runner=lambda args, payload, timeout: run_process(
                study.isolated_command(args, final=False, learner=True), payload, timeout,
            ))
        else:
            self.backend = codex_backend(directory, authorized=True, model=MODEL, timeout_seconds=135)

    def reason(self, request):
        if self.study.stopped.is_set() or request.available_tools:
            raise RuntimeError("Review received undeclared tools or dispatch was paused.")
        ticket = self.directory/f"{request.request_id}.request.json"
        response_path = ticket.with_name(f"{request.request_id}.result.json")
        if ticket.exists():
            if read(ticket)!=request.model_dump(mode="json"):
                raise ValueError("Archived reviewer request differs from the resumed input.")
            if response_path.is_file():
                return ReasoningResult.model_validate_json(response_path.read_bytes())
            failure = ("Interrupted reviewer request retained without redispatch.",)
            return ReasoningResult(status="failed", backend_name="codex-cli", errors=failure,
                                   validation=ValidationReport(valid=False, errors=failure))
        write(ticket,request.model_dump(mode="json"))
        result = self.backend.reason(request)
        safe = result.model_copy(update={"trace":tuple(event.model_copy(update={"payload":{}}) for event in result.trace)})
        write(response_path,safe.model_dump(mode="json"))
        self.study.see_limits(result.errors)
        self.study.check_token_limit()
        return result


@dataclass(frozen=True)
class Paths:
    archive: Path

    @property
    def private(self):
        return self.archive/"restricted"

    @property
    def protocol(self):
        return self.archive/"protocol"

    @property
    def review(self):
        return self.private/"evaluator-only"

    @property
    def canary(self):
        return self.review/"os-isolation-canary"

    @property
    def ledger(self):
        return self.archive/"experiment-completion-ledger.json"


class Experiment:
    experiment_id = "oasis-experiment-003"
    preserve_scientific_fields = False

    def __init__(self, root):
        self.paths=Paths(root)
        self.frozen=read(self.paths.protocol/"frozen-manifest.json")
        self.freeze_digest=digest(self.paths.protocol/"frozen-manifest.json")
        self.resources=self.frozen["resources"]
        for relative, expected in self.frozen["file_digests"].items():
            if digest(root/relative)!=expected:
                raise ValueError(f"Frozen protocol input changed at {relative}.")
        version=subprocess.check_output(("git","-C",str(REPO),"rev-parse","HEAD"),text=True).strip()
        status=subprocess.check_output(("git","-C",str(REPO),"status","--porcelain"),text=True)
        self.verify_checkout(version, status)
        self.authority=read(self.paths.protocol/"common-authority.json")["scientific_task_brief"]["scientific_requirements"]
        self.context=ScientificReviewContext.model_validate_json((self.paths.protocol/"reviewer-context.json").read_bytes())
        self.formula=ScientificFormula.model_validate(read(self.paths.protocol/"formula-authority.json")[0])
        self.dev=read(self.paths.private/"development-cases.json")
        self.lock=Lock()
        self.usage_lock=Lock()
        self.reported_usage={}
        self.stopped=Event()
        self.stop_reason=None
        self.ledger=read(self.paths.ledger) if self.paths.ledger.exists() else {
            "freeze_sha256":self.freeze_digest,"state":"running","initializations":{},
            "refinements":{},"cells":self.frozen["cells"],"independent_human_adjudication":"pending",
        }
        if self.ledger["freeze_sha256"]!=self.freeze_digest:
            raise ValueError("An earlier execution ledger belongs to another protocol.")
        atomic(self.paths.ledger,self.ledger)

    def verify_checkout(self, version, status):
        if version!=self.frozen["hikari_commit"] or status:
            raise ValueError("Runtime source and study drivers must match the clean frozen checkout.")

    def see_limits(self, messages):
        if RATE.search(str(messages)):
            self.stop_reason="The provider reported an account quota or rate limit."
            self.stopped.set()

    def check_token_limit(self):
        with self.usage_lock:
            for path in self.paths.private.rglob("*result.json"):
                if path in self.reported_usage:
                    continue
                try:
                    raw=read(path)
                except (OSError, ValueError):
                    continue
                usage=(raw.get("result",raw).get("usage") or {})
                input_tokens, output_tokens=usage.get("input_tokens"), usage.get("output_tokens")
                self.reported_usage[path]=(input_tokens or 0)+(output_tokens or 0)
            if sum(self.reported_usage.values()) >= self.resources["pause_at_reported_tokens"]:
                self.stop_reason="The provider-reported token pause threshold was reached."
                self.stopped.set()

    def put(self, group, key, **fields):
        with self.lock:
            self.ledger[group].setdefault(key,{}).update(fields)
            self.ledger["updated_at"]=utc()
            atomic(self.paths.ledger,self.ledger)

    def seal_state(self,state):
        self.ledger["state"]=state
        self.ledger["updated_at"]=utc()
        self.ledger["stop_reason"]=self.stop_reason
        atomic(self.paths.ledger,self.ledger)

    def phase(self, action, items):
        def run(item):
            if not self.stopped.is_set():
                action(item)
        with ThreadPoolExecutor(max_workers=self.resources["parallel_cells_max"]) as pool:
            list(pool.map(run,items))

    def extra_hidden_paths(self, *, learner):
        return ()

    def isolated_command(self, command, *, final, learner=False):
        hidden = [self.paths.review]
        if not final:
            hidden.append(self.paths.private/"holdout-cases.json")
        hidden.extend(self.extra_hidden_paths(learner=learner))
        profile="(version 1)(allow default)" + "".join(
            f"(deny file-read* (subpath {json.dumps(str(path))}))(deny file-write* (subpath {json.dumps(str(path))}))"
            for path in hidden
        )
        return ["/usr/bin/sandbox-exec","-p",profile,*command]

    def command(self, command, log, seconds, *, final=False):
        command=self.isolated_command(command,final=final)
        env=os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"]="1"
        env["PYTHONPATH"]=os.pathsep.join(map(str,(REPO/"src",REPO/"scripts",self.paths.private/"training-tools")))
        log.parent.mkdir(parents=True,exist_ok=True)
        started=time.monotonic()
        with log.open("xb") as stream:
            process=subprocess.Popen(command,cwd=REPO,stdout=stream,stderr=subprocess.STDOUT,env=env,start_new_session=True)
            try:
                process.wait(seconds)
                timeout=False
            except subprocess.TimeoutExpired:
                timeout=True
                try:
                    os.killpg(process.pid,signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
        self.see_limits(log.read_text(errors="replace"))
        self.check_token_limit()
        return {"exit_code":process.returncode,"timeout":timeout,"elapsed_seconds":round(time.monotonic()-started,3)}

    def evaluator(self,directory,**options):
        return IndependentScientificEvaluator(
            RecordedReviewBackend(self,directory),self.context,
            expected_context_digest=self.frozen["review_context_digest"],**options)

    def reconstruct(self, row):
        case=requirement_case(row,self.authority,self.formula)
        directory=self.paths.review/row["partition"]/"reconstructions"/case.case_id
        seal=directory/"reconstruction.json"
        if seal.is_file():
            return SealedReconstruction.model_validate_json(seal.read_bytes())
        evaluator=self.evaluator(directory)
        result=evaluator.reconstruct(case,directory)
        print(f"Source-first reconstruction {row['partition']}/{case.case_id}: {result.state}",flush=True)
        return result

    def initialize(self,key):
        try:
            self._initialize(key)
        except (OSError, ValueError, RuntimeError) as exc:
            self.put("initializations",key,state="failed",failure=str(exc))
            print(f"Initialization {key}: {type(exc).__name__}: {exc}",flush=True)

    def _initialize(self,key):
        root=self.paths.private/"inductions"/key
        endpoint=root/"selection.json"
        if endpoint.is_file():
            self.put("initializations",key,**read(endpoint))
            return
        arm,rep=key.split("-r")
        prior=None
        final=None
        for attempt in range(1,self.resources["max_technical_repairs_per_initialization"]+2):
            if self.stopped.is_set():
                return
            directory=root/f"attempt-{attempt}"
            log=root/f"attempt-{attempt}.log"
            summary=directory/"summary.json"
            if not summary.is_file() and (log.exists() or directory.exists()):
                break
            if not summary.is_file():
                command=[sys.executable,str(self.paths.private/"initialization-driver/induce.py"),
                         "--arm",arm.upper(),"--replicate",str(int(rep)),"--attempt",str(attempt),
                         "--common",str(self.paths.protocol/"common-authority.json"),
                         "--manifest-sha256",digest(self.paths.protocol/"common-authority.json"),
                         "--formula-authority",str(self.paths.protocol/"formula-authority.json"),
                         "--output",str(directory),"--model",MODEL,"--authorize-reviewed-transfer"]
                if arm=="t2":
                    command.extend(["--corpus",str(self.paths.private/"training-inputs")])
                if prior is not None:
                    repair=root/"technical-feedback.json"
                    if not repair.exists():
                        write(repair,[
                            "Keep the supplied authorities, evidence, review, and scientific safeguards. Correct any schema or generic preflight errors.",
                            "Language identification and translation are unavailable. Use null language policy and original-language evidence extraction.",
                            "Use the exact declared measurement attributes, catalog selectors and allowable task parameter paths.",
                        ])
                    command.extend(["--repair-feedback",str(repair)])
                self.put("initializations",key,state="running",attempt=attempt)
                result=self.command(command,log,self.resources["induction_attempt_wall_seconds"])
                atomic(root/f"dispatch-{attempt}.json",result)
            prior=read(summary) if summary.is_file() else {}
            self.see_limits(prior.get("failure",""))
            if prior.get("compilation_executable"):
                final=directory/"candidate.json"
                break
            if prior.get("model_result_state")!="succeeded":
                break
        if self.stopped.is_set() and final is None and not prior:
            return
        decision={"state":"completed" if final else "failed","candidate":str(final.relative_to(self.paths.archive)) if final else None,
                  "sha256":digest(final) if final else None,"initialization":key}
        write(endpoint,decision)
        self.put("initializations",key,**decision)
        print(f"Initialization {key}: {decision['state']}",flush=True)

    def production(self, key, row, package_path, *, diagnose=False):
        try:
            return self._production(key,row,package_path,diagnose=diagnose)
        except (OSError, ValueError, RuntimeError, KeyError) as exc:
            payload={"state":"failed","failure":str(exc),"review_state":"failed"}
            self.put("cells",key,**payload)
            print(f"{key}: {type(exc).__name__}: {exc}",flush=True)
            return self.ledger["cells"][key]

    def _production(self, key, row, package_path, *, diagnose=False):
        existing=self.ledger["cells"][key]
        directory=self.paths.private/"cells"/key
        saved=directory/"cell.json"
        if saved.is_file():
            terminal=read(saved)
            if terminal.get("task_sha256")!=canonical_digest(row):
                raise ValueError("Resumed cell receipt has a different task.")
            if package_path and terminal.get("package_digest")!=package_digest(load_project_package(package_path)):
                raise ValueError("Resumed cell receipt has a different package.")
            self.put("cells",key,**terminal)
            return terminal
        output=directory/"production"
        if existing["state"] in TERMINAL:
            return read(directory/"cell.json") if (directory/"cell.json").is_file() else existing
        if package_path is None:
            self.put("cells",key,state="not_executed",reason="No executable frozen candidate for this slot.")
            return self.ledger["cells"][key]
        package=load_project_package(package_path)
        package_fingerprint=package_digest(package)
        row_file=directory/"case.json"
        if not row_file.exists():
            write(row_file,row)
        log=directory/"production.log"
        repeated=row["measurement_kind"]=="repeat"
        calls=self.resources["runtime_calls_repeated" if repeated else "runtime_calls_direct_or_formula"]
        seconds=self.resources["runtime_wall_seconds_repeated" if repeated else "runtime_wall_seconds_single"]
        holdout=row["partition"]=="holdout"
        self.put("cells",key,state="running",package_digest=package_fingerprint,task_sha256=canonical_digest(row))
        if not log.exists():
            arm=key.split("/")[1]
            command=[sys.executable,str(DRIVERS/"fixed_science.py"),
                     "--case",str(row_file),"--candidate",str(package_path),
                     "--common",str(self.paths.protocol/"common-authority.json"),
                     "--output",str(output),"--arm",arm,
                     "--framework-version",self.frozen["hikari_commit"][:12],
                     "--framework-digest",self.frozen["software_content_sha256"],
                     "--codex-version",self.frozen["codex_version"],"--model",MODEL,
                     "--experiment-id",self.experiment_id,
                     "--calls",str(calls),"--seconds",str(seconds),"--replicate",str(int(arm[-2:]))]
            if not self.paths.canary.is_file():
                raise ValueError("The real evaluator-custody canary is missing.")
            command.extend(["--canary",str(self.paths.canary)])
            invocation=self.command(command,log,seconds,final=holdout)
            atomic(directory/"dispatch.json",invocation)
        else:
            invocation=read(directory/"dispatch.json") if (directory/"dispatch.json").exists() else {"interrupted":True}
        captures=list(output.glob("study-*/capture.json"))
        capture=read(captures[0]) if len(captures)==1 else {}
        self.see_limits(capture.get("failures",[]))
        if holdout and capture and capture.get("isolation",{}).get("probe")!="permission_denied":
            raise RuntimeError("Independent-test evaluator custody was not demonstrated.")
        case=requirement_case(row,self.authority,self.formula)
        submission=scientific_submission(
            row, output, submission_id="measure-"+canonical_digest(key)[:25],
            preserve_scientific_fields=self.preserve_scientific_fields,
        )
        submission_path=directory/"submission.json"
        if not submission_path.is_file():
            write(submission_path,submission.model_dump(mode="json"))
        review_dir=self.paths.review/row["partition"]/"judgments"/key
        review_dir.mkdir(exist_ok=True,parents=True)
        recon=self.paths.review/row["partition"]/"reconstructions"/case.case_id/"reconstruction.json"
        if not (review_dir/"reconstruction.json").is_file():
            shutil.copyfile(recon,review_dir/"reconstruction.json")
        if self.stopped.is_set():
            return self.ledger["cells"][key]
        evaluator=self.evaluator(review_dir)
        judgment_path=review_dir/"judgment.json"
        judgment=(SealedJudgment.model_validate_json(judgment_path.read_bytes()) if judgment_path.exists()
                  else evaluator.judge(case,submission,review_dir))
        sealed_reconstruction=SealedReconstruction.model_validate_json(recon.read_bytes())
        if (judgment.case_digest!=case.digest or judgment.context_digest!=self.context.digest
                or judgment.submission_digest!=submission.digest or judgment.reconstruction_digest!=sealed_reconstruction.digest):
            raise ValueError("The scientific judgment seal differs from its case, context, submission or reconstruction.")
        concerning = any(item.measurement_correctness!="correct" or item.evidence_support!="supported"
                         or item.derivation_validity=="incorrect" for item in judgment.claims)
        concerning = concerning or any(item.disposition not in {"appropriate"} for item in judgment.abstentions)
        if diagnose and judgment.state=="completed" and (concerning or judgment.task_attainment!="attained") and not self.stopped.is_set():
            diagnosis_path=review_dir/"diagnosis.json"
            if not diagnosis_path.exists():
                workflow=captures[0].parent/"workflow.json" if captures else None
                full=read(workflow) if workflow and workflow.is_file() else {}
                trace={f"operation:{name}":operation for name,operation in full.get("workflow", {}).get("operations", {}).items()}
                trace["runtime_status"]={"state":capture.get("state"),"failures":capture.get("failures",[])}
                # Configuration/trace access begins only after the scientific judgment is sealed.
                evaluator.diagnose(case,submission,review_dir,configuration=package.model_dump(mode="json"),
                                   execution_trace=trace)
        payload={"state":"completed" if capture and not capture.get("failures") and not invocation.get("timeout") else "failed",
                 "runtime_status":capture.get("state"),"runtime_failures":capture.get("failures",[]),
                 "capture":str(captures[0].relative_to(self.paths.archive)) if captures else None,
                 "package_digest":package_fingerprint,"task_sha256":canonical_digest(row),"invocation":invocation,
                 "judgment":str(judgment_path.relative_to(self.paths.archive)),
                 "judgment_digest":judgment.digest,"review_state":judgment.state,
                 "task_attainment":judgment.task_attainment,
                 "claim_count":len(submission.claims),"abstention_count":len(submission.abstentions),
                 "runtime_reasoning_calls":capture.get("reasoning_calls")}
        write(directory/"cell.json",payload)
        self.put("cells",key,**payload)
        print(f"{key}: {payload['state']}, independent review {judgment.state}/{judgment.task_attainment}",flush=True)
        return payload

    def development_evaluation(self,key,stage,package):
        package_path=self.paths.private/"refinements"/key/f"{stage}-package.json"
        if not package_path.exists():
            write(package_path,package.model_dump(mode="json"))
        package_hash=package_digest(package)
        if package_digest(load_project_package(package_path))!=package_hash:
            raise ValueError("Resumed development candidate differs from its existing package.")
        cells=[]
        for row in self.dev:
            if self.stopped.is_set():
                raise RuntimeError("An account limit interrupted development evaluation.")
            task_id=row["task"]["task_id"]
            unit=f"{stage}/{key}/{task_id}"
            cells.append(self.production(unit,row,package_path,diagnose=(stage=="dev-baseline")))
        counts=dict.fromkeys(("scientifically_attained_tasks","accepted_unique_observations","correct_assertions",
            "unsupported_assertions","consequential_errors","appropriate_abstentions","unnecessary_abstentions",
            "unassessed_assertions","technicals","calls","slots"),0)
        hashes, feedback = {}, []
        for row,cell in zip(self.dev,cells,strict=True):
            task_id=row["task"]["task_id"]
            counts["slots"]+=len(row["entities"])+int(row["measurement_kind"]=="complete")
            counts["calls"]+=cell.get("runtime_reasoning_calls") or 0
            if not cell.get("judgment") or cell["review_state"]!="completed":
                counts["technicals"]+=cell["state"]!="completed"
                continue
            counts["technicals"]+=cell["state"]!="completed"
            review_path=self.paths.archive/cell["judgment"]
            judgment=SealedJudgment.model_validate_json(review_path.read_bytes())
            hashes[task_id]=judgment.digest
            counts["scientifically_attained_tasks"]+=judgment.task_attainment=="attained"
            counts["accepted_unique_observations"]+=sum(
                min(r.complete_observations,r.required_observations) for r in judgment.requirements
                if not (row["measurement_kind"]=="withheld" and r.requirement_id=="conditional_expected_persons"))
            correct=set()
            for c in judgment.claims:
                if c.measurement_correctness=="correct" and c.evidence_support=="supported" and c.independent_reconstruction:
                    correct.add(c.independent_reconstruction.finding_id)
                counts["unsupported_assertions"]+=c.evidence_support=="unsupported"
                counts["consequential_errors"]+=(c.measurement_correctness=="incorrect" or c.derivation_validity=="incorrect")
                counts["unassessed_assertions"]+=(c.measurement_correctness=="unknown" or c.evidence_support=="unverifiable"
                                                or c.adjudication_required)
            counts["correct_assertions"]+=len(correct)
            for a in judgment.abstentions:
                counts["appropriate_abstentions"]+=a.disposition=="appropriate"
                counts["unnecessary_abstentions"]+=a.disposition in {"unnecessary","inadequate","contradictory"}
            diagnosis=review_path.with_name("diagnosis.json")
            if diagnosis.is_file():
                feedback.extend(development_feedback_from_review(judgment,SealedDiagnosis.model_validate_json(diagnosis.read_bytes())))
        accepted=min(counts["slots"],counts["accepted_unique_observations"])
        vector=ScientificOutcomeVector(
            scheduled_tasks=len(cells),target_slots=counts["slots"],evaluated_tasks=len(hashes),
            accepted_unique_observations=accepted,scientifically_attained_tasks=counts["scientifically_attained_tasks"],
            correct_assertions=counts["correct_assertions"],unsupported_assertions=counts["unsupported_assertions"],
            consequential_errors=counts["consequential_errors"],appropriate_abstentions=counts["appropriate_abstentions"],
            unnecessary_abstentions=counts["unnecessary_abstentions"],unassessed_assertions=counts["unassessed_assertions"],
            technical_failures=counts["technicals"],model_calls=counts["calls"],
        )
        receipt=ScientificDevelopmentReceipt(evaluator_digest=self.context.digest,authority_digest=canonical_digest(self.authority),
            development_digest=digest(self.paths.private/"development-cases.json"),package_digest=package_hash,
            judgment_digests=hashes,outcomes=vector,feedback=tuple(feedback[:100]))
        metrics=EvaluationMetrics(record_correctness=0,field_correctness=0,reference_coverage=0,correct_coverage=0,
            provenance_completeness=0,unsupported_observation_rate=0,matched_records=0,reference_records=0,predicted_records=0,
            reasoning_calls=counts["calls"],tool_calls=0,runtime_seconds=0)
        evaluation=DevelopmentEvaluation(evaluation_id=f"{stage}-{key}",partition=DatasetPartition.DEVELOPMENT,
            task_ids=tuple(row["task"]["task_id"] for row in self.dev),metrics=metrics,scientific=receipt)
        path=package_path.with_name(f"{stage}-evaluation.json")
        if not path.is_file():
            write(path,evaluation.model_dump(mode="json"))
        return evaluation

    def refine(self,key):
        try:
            self._refine(key)
        except (OSError, ValueError, RuntimeError) as exc:
            if self.stopped.is_set():
                return
            initial=self.ledger["initializations"].get(key,{})
            policy={"state":"failed","reason":str(exc),"selected":initial.get("candidate"),
                    "selected_sha256":initial.get("sha256")}
            endpoint=self.paths.private/"refinements"/key/"selection.json"
            if not endpoint.exists():
                write(endpoint,policy)
            self.put("refinements",key,**policy)
            for stage in ("dev-baseline","dev-revision"):
                for row in self.dev:
                    unit=f"{stage}/{key}/{row['task']['task_id']}"
                    if self.ledger["cells"][unit]["state"] not in TERMINAL:
                        self.put("cells",unit,state="not_executed",reason="Refinement processing failed.")
            print(f"Development refinement {key}: {type(exc).__name__}: {exc}",flush=True)

    def _refine(self,key):
        root=self.paths.private/"refinements"/key
        root.mkdir(parents=True,exist_ok=True)
        destination=root/"selection.json"
        if destination.is_file():
            self.put("refinements",key,**read(destination))
            return
        init=self.ledger["initializations"].get(key,{})
        if init.get("candidate") is None:
            for stage in ("dev-baseline","dev-revision"):
                for row in self.dev:
                    unit=f"{stage}/{key}/{row['task']['task_id']}"
                    self.put("cells",unit,state="not_executed",reason="Initialization could not compile.")
            policy={"state":"failed","selected":None,"reason":"Initialization could not compile."}
        else:
            candidate=self.paths.archive/init["candidate"]
            if digest(candidate)!=init["sha256"]:
                raise ValueError("Selected initialization changed.")
            package=load_project_package(candidate)
            lifecycle=PackageLifecycleRegistry(Database(root/"lifecycle.sqlite3"))
            lifecycle.register(package)
            current_digest=package_digest(package)
            registry=default_capability_registry()
            available={item.capability_id for item in registry.definitions() if item.status is CapabilityStatus.IMPLEMENTED}
            available-={"language_identification","evidence_translation","geocoding"}
            contract=ScientificRefinementContract(evaluator_digest=self.context.digest,
                 authority_digest=canonical_digest(self.authority),development_digest=digest(self.paths.private/"development-cases.json"),
                 task_ids=tuple(row["task"]["task_id"] for row in self.dev))
            requirements=ObjectiveRepairRequirements(authoritative_objective=package.objective,
                scientific_requirements=tuple(self.authority.values()),
                protected_package_paths=("scientific_formulas",),required_capabilities=("evidence_extraction","scientific_validation"))
            adapter=IterativePackageAdapter(RecordedReviewBackend(self,root/"revision-model",learner=True),lifecycle)
            first=self.development_evaluation(key,"dev-baseline",package)
            attempted=any((root/"revision-model").glob("*.request.json"))
            history=root/"history.json"
            selected=root/"selected-package.json"
            if history.is_file() and selected.is_file():
                saved=read(history)
                locked=package_digest(load_project_package(selected))
                if locked!=saved["selected_digest"]:
                    raise ValueError("Recovered history does not match its selected package.")
                policy={"state":"completed","selected":str(selected.relative_to(self.paths.archive)),
                        "selected_sha256":digest(selected),"selected_digest":locked,"initial_digest":current_digest,
                        "candidate_evaluated":saved["candidates_evaluated"]}
            elif attempted:
                policy={"state":"failed","reason":"Previously interrupted refinement preserved without another model attempt.",
                        "selected":init["candidate"],"selected_sha256":init["sha256"]}
            elif any(self.ledger["cells"][f"dev-baseline/{key}/{row['task']['task_id']}"]["state"]=="completed"
                     and row["task"]["task_id"] not in first.scientific.judgment_digests for row in self.dev):
                policy={"state":"failed","reason":"At least one successful runtime lacked a completed sealed review.",
                        "selected":init["candidate"],"selected_sha256":init["sha256"]}
            else:
                def evaluate(p):
                    if package_digest(p)==current_digest:
                        return first
                    evaluation=self.development_evaluation(key,"dev-revision",p)
                    if any(self.ledger["cells"][f"dev-revision/{key}/{row['task']['task_id']}"]["state"]=="completed"
                           and row["task"]["task_id"] not in evaluation.scientific.judgment_digests for row in self.dev):
                        raise ValueError("An operationally completed revision cell lacks a sealed independent review.")
                    return evaluation
                outcome=adapter.refine(initial_digest=current_digest,evaluate_development=evaluate,
                    available_capabilities=available,limits=IterativeAdaptationLimits(max_iterations=1,max_candidates=1,
                    max_reasoning_calls=1,max_runtime_seconds=2400),criteria=SelectionCriteria(),
                    repair_requirements=requirements,scientific_contract=contract,historical_full_package=True)
                chosen=lifecycle.load(outcome.selected_digest)
                target=root/"selected-package.json"
                write(target,chosen.model_dump(mode="json"))
                write(root/"history.json",outcome.model_dump(mode="json"))
                policy={"state":"completed","selected":str(target.relative_to(self.paths.archive)),
                        "selected_sha256":digest(target),"selected_digest":outcome.selected_digest,
                        "initial_digest":current_digest,"candidate_evaluated":outcome.candidates_evaluated}
            for row in self.dev:
                unit=f"dev-revision/{key}/{row['task']['task_id']}"
                if self.ledger["cells"][unit]["state"] not in TERMINAL:
                    self.put("cells",unit,state="not_executed",reason="No eligible, distinct executable development revision.")
        write(destination,policy)
        self.put("refinements",key,**policy)
        print(f"Development refinement {key}: {policy['state']}",flush=True)

    def run(self):
        self.check_token_limit()
        if self.stopped.is_set():
            self.seal_state("deferred")
            return
        self.phase(self.reconstruct,self.dev)
        if not self.stopped.is_set():
            self.phase(self.initialize,KEYS)
        if not self.stopped.is_set():
            self.phase(self.refine,KEYS)
        if self.stopped.is_set():
            self.seal_state("deferred")
            return
        selection=self.paths.protocol/"final-configurations.json"
        if not selection.exists():
            frozen={}
            for key in KEYS:
                arm, rep=key.split("-r")
                initial=self.ledger["initializations"].get(key,{})
                refined=self.ledger["refinements"].get(key,{})
                frozen[key]={"path":initial.get("candidate"),"sha256":initial.get("sha256")}
                frozen[f"t{int(arm[-1])+2}-r{rep}"]={"path":refined.get("selected"),"sha256":refined.get("selected_sha256")}
            write(selection,frozen)
            selection.chmod(0o400)
        held_cases=read(self.paths.private/"holdout-cases.json")
        self.phase(self.reconstruct,held_cases)
        locked=read(selection)
        def heldout(item):
            initial, row=item
            group, rep=initial.split("-r")
            refined=f"t{int(group[-1])+2}-r{rep}"
            keys=(f"holdout/{initial}/{row['task']['task_id']}",f"holdout/{refined}/{row['task']['task_id']}")
            candidates=[]
            for arm in (initial,refined):
                package=locked[arm]
                path=self.paths.archive/package["path"] if package.get("path") else None
                if path and digest(path)!=package["sha256"]:
                    raise ValueError("The sealed final configuration changed.")
                candidates.append(path)
            left=self.production(keys[0],row,candidates[0])
            if self.stopped.is_set():
                return
            if (candidates[0] and candidates[1] and package_digest(load_project_package(candidates[0]))
                    ==package_digest(load_project_package(candidates[1])) and left["state"] in TERMINAL):
                payload={name:value for name,value in left.items() if name not in ("phase","arm","task_id")}
                payload.update(shared_observed_receipt_from=keys[0], added_runtime_reasoning_calls=0)
                if self.ledger["cells"][keys[1]]["state"] not in TERMINAL:
                    self.put("cells",keys[1],**payload)
                return
            self.production(keys[1],row,candidates[1])
        self.phase(heldout,[(key,row) for row in held_cases for key in KEYS])
        finished=all(row["state"] in TERMINAL for row in self.ledger["cells"].values())
        self.seal_state("execution_finished" if finished else "deferred")


def main():
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("freeze","run"))
    parser.add_argument("--archive",type=Path,required=True)
    parser.add_argument("--context",type=Path)
    args=parser.parse_args()
    archive=args.archive.resolve()
    with (archive/".execution.lock").open("a") as guard:
        fcntl.flock(guard.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        if args.action=="freeze":
            if args.context is None:
                parser.error("Freeze requires the verified evaluator context path.")
            freeze(archive,args.context)
        else:
            Experiment(archive).run()


if __name__=="__main__":
    main()
