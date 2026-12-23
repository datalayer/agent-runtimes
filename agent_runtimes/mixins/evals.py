# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Evals management mixin for Datalayer Core."""

from __future__ import annotations

import hashlib
import os
import re
from typing import Any, Optional

import requests


class EvalsMixin:
    """Mixin for managing evals, experiments, runs, and live monitoring."""

    def _evals_request(
        self,
        path: str,
        *,
        method: str,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
        params: Optional[dict[str, Any]] = None,
        json_body: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        query: dict[str, Any] = dict(params or {})
        resolved_account_uid = (
            billing_entity_uid
            or account_uid
            or os.environ.get("DATALAYER_ACCOUNT_UID")
            or os.environ.get("DATALAYER_BILLING_ENTITY_UID")
        )
        if resolved_account_uid:
            query["account_uid"] = resolved_account_uid
        response = self._fetch(
            f"{self.urls.ai_agents_url}/api/ai-agents/v1/evals{path}",
            method=method,
            params=query,
            json=json_body,
        )
        return response.json()

    def evals_list_evals(
        self,
        *,
        kind: Optional[str] = None,
        run_environment: Optional[str] = None,
        q: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if kind:
            params["kind"] = kind
        if run_environment:
            params["run_environment"] = run_environment
        if q:
            params["q"] = q
        return self._evals_request(
            "/evalsets",
            method="GET",
            params=params,
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_create_eval(
        self,
        *,
        name: str,
        description: str = "",
        run_environment: str = "sdk",
        kind: str = "batch",
        schema: Optional[dict[str, Any]] = None,
        evalset_evaluators: Optional[list[dict[str, Any]]] = None,
        report_evaluators: Optional[list[dict[str, Any]]] = None,
        tags: Optional[list[str]] = None,
        metadata: Optional[dict[str, Any]] = None,
        cases: Optional[list[dict[str, Any]]] = None,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        body = {
            "name": name,
            "description": description,
            "run_environment": run_environment,
            "kind": kind,
            "schema": schema or {},
            "evalset_evaluators": evalset_evaluators or [],
            "report_evaluators": report_evaluators or [],
            "tags": tags or [],
            "metadata": metadata or {},
            "cases": cases or [],
        }
        return self._evals_request(
            "/evalsets",
            method="POST",
            json_body=body,
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_create_eval_from_spec(
        self,
        *,
        spec: dict[str, Any],
        name: Optional[str] = None,
        description: Optional[str] = None,
        run_environment: Optional[str] = None,
        kind: Optional[str] = None,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        # One derivation of the body for every caller (the schema module is
        # what the CLI, the action and the service's import share); the
        # overrides given here replace the spec's own values.
        from agent_runtimes.evals.spec_schema import evalset_payload_from_spec

        payload = evalset_payload_from_spec(spec)
        if name is not None:
            payload["name"] = str(name).strip()
        if description is not None:
            payload["description"] = str(description)
        if run_environment is not None:
            payload["run_environment"] = str(run_environment)
        if kind is not None:
            payload["kind"] = str(kind)
        if not payload["name"]:
            raise ValueError("spec.name is required when name is not provided")

        return self.evals_create_eval(
            **payload,
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_import_eval(
        self,
        *,
        spec: dict[str, Any],
        run_environment: Optional[str] = None,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        """Import an ``*.evalset.json`` spec through the service's own import
        route — the one the wizard uses — so the derivation from the spec
        happens once, server-side. The answer carries the evalset; a spec
        naming an evaluator the platform cannot run, or a case
        ``equals_expected`` would grade with no expected output, is refused
        with 400 naming them.
        """
        body: dict[str, Any] = {"spec": spec}
        if run_environment:
            body["run_environment"] = str(run_environment)
        return self._evals_request(
            "/evalsets/import",
            method="POST",
            json_body=body,
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_list_adapters(
        self,
        *,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        """The external frameworks this deployment offers, with their versions."""
        return self._evals_request(
            "/adapters",
            method="GET",
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_inspect_source(
        self,
        *,
        framework: str,
        filename: str,
        content_base64: str,
        options: Optional[dict[str, Any]] = None,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        """Keep a framework's archive by its digest and inspect it in a sandbox."""
        return self._evals_request(
            f"/adapters/{framework}/inspect",
            method="POST",
            json_body={
                "filename": filename,
                "content_base64": content_base64,
                "options": options or {},
            },
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_get_inspection(
        self,
        inspection_id: str,
        *,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        """An inspection under way, or what it found."""
        return self._evals_request(
            f"/adapters/inspections/{inspection_id}",
            method="GET",
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_import_external(
        self,
        *,
        inspection_id: str,
        selection: Optional[dict[str, Any]] = None,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        """A benchmark and its experiments, from what an inspection found."""
        return self._evals_request(
            "/evalsets/import",
            method="POST",
            json_body={
                "external": {
                    "inspection_id": inspection_id,
                    "selection": selection or {},
                }
            },
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_set_public(
        self,
        evalset_id: str,
        *,
        public: bool,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        """Publish a benchmark, its source with it, or take it back."""
        return self._evals_request(
            f"/evalsets/{evalset_id}/public",
            method="PATCH",
            json_body={"is_public": public},
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_download_source(
        self,
        evalset_id: str,
        *,
        version: Optional[int] = None,
        public: bool = False,
    ) -> tuple[bytes, str, str]:
        """An imported benchmark's source: its bytes, its name and its digest.

        `public` asks as a reader of its Library page, with no credential at
        all: what anybody can download, and only once it is published. The
        bytes are checked against the digest the service says they have.
        """
        base = f"{self.urls.ai_agents_url}/api/ai-agents/v1/evals"
        if public:
            response = requests.get(
                f"{base}/public/evalsets/{evalset_id}/external-source", timeout=120
            )
            response.raise_for_status()
        else:
            response = self._fetch(
                f"{base}/evalsets/{evalset_id}/external-source",
                method="GET",
                params={"version": version} if version else {},
            )
        data = response.content
        digest = str(response.headers.get("x-content-sha256") or "")
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(
                f"The source of {evalset_id} does not match its digest {digest!r}."
            )
        named = re.search(
            r'filename="([^"]+)"', str(response.headers.get("content-disposition"))
        )
        return data, named.group(1) if named else digest, digest

    def evals_export_eval(
        self,
        evalset_id: str,
        *,
        format: str = "json",
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        """The evalset as a spec (``json``) or as a pydantic-evals dataset."""
        return self._evals_request(
            f"/evalsets/{evalset_id}/export",
            method="GET",
            params={"format": format},
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_get_eval(
        self,
        evalset_id: str,
        *,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        """The evalset, its cases with their ids and metadata."""
        return self._evals_request(
            f"/evalsets/{evalset_id}",
            method="GET",
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_update_eval(
        self,
        evalset_id: str,
        *,
        changes: dict[str, Any],
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        """Change an evalset: only the fields given are sent, the rest stay."""
        return self._evals_request(
            f"/evalsets/{evalset_id}",
            method="PATCH",
            json_body=changes,
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_list_subjects(
        self,
        *,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        """What an experiment can run: the subject kinds, which execute, and
        the models AI Inference offers.
        """
        return self._evals_request(
            "/subjects",
            method="GET",
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_delete_eval(
        self,
        evalset_id: str,
        *,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        return self._evals_request(
            f"/evalsets/{evalset_id}",
            method="DELETE",
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_get_public_eval(
        self,
        evalset_id: str,
    ) -> dict[str, Any]:
        response = self._fetch(
            f"{self.urls.ai_agents_url}/api/ai-agents/v1/evals/public/evalsets/{evalset_id}",
            method="GET",
        )
        return response.json()

    def evals_clone_eval(
        self,
        evalset_id: str,
        *,
        name: Optional[str] = None,
        derivation: str = "fork",
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        """Take a benchmark into the account: `fork` to change it, `compare` to run it."""
        body: dict[str, Any] = {"derivation": derivation}
        if name:
            body["name"] = name
        return self._evals_request(
            f"/evalsets/{evalset_id}/clone",
            method="POST",
            json_body=body,
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_list_versions(
        self,
        evalset_id: str,
        *,
        limit: int = 100,
        offset: int = 0,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        """Every version of a benchmark's definition, newest first."""
        return self._evals_request(
            f"/evalsets/{evalset_id}/versions",
            method="GET",
            params={"limit": limit, "offset": offset},
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_compare_launches(
        self,
        evalset_id: str,
        *,
        launch_ids: Optional[list[str]] = None,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        """Compare launches of one benchmark side by side, the first named the baseline."""
        return self._evals_request(
            f"/evalsets/{evalset_id}/comparison",
            method="GET",
            params={"launches": ",".join(launch_ids or [])},
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_get_public_leaderboard(self, evalset_id: str) -> dict[str, Any]:
        """The subjects that ran a published benchmark, best first: published runs only."""
        return self._evals_request(
            f"/public/evalsets/{evalset_id}/leaderboard", method="GET"
        )

    def evals_list_cases(
        self,
        evalset_id: str,
        *,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        """The cases (tasks) of a benchmark."""
        return self._evals_request(
            f"/evalsets/{evalset_id}/cases",
            method="GET",
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_create_case(
        self,
        evalset_id: str,
        *,
        name: str,
        inputs: Optional[dict[str, Any]] = None,
        expected_output: Any = None,
        evaluators: Optional[list[dict[str, Any]]] = None,
        metadata: Optional[dict[str, Any]] = None,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        """Add a case (task) to a benchmark."""
        return self._evals_request(
            f"/evalsets/{evalset_id}/cases",
            method="POST",
            json_body={
                "name": name,
                "inputs": inputs or {},
                "expected_output": expected_output,
                "evaluators": evaluators or [],
                "metadata": metadata or {},
            },
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_update_case(
        self,
        evalset_id: str,
        case_id: str,
        *,
        changes: dict[str, Any],
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        """Change a case: only the fields given are sent, the rest stay."""
        return self._evals_request(
            f"/evalsets/{evalset_id}/cases/{case_id}",
            method="PATCH",
            json_body=changes,
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_delete_case(
        self,
        evalset_id: str,
        case_id: str,
        *,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        """Remove a case from a benchmark."""
        return self._evals_request(
            f"/evalsets/{evalset_id}/cases/{case_id}",
            method="DELETE",
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_list_publications(
        self,
        evalset_id: str,
        *,
        limit: int = 50,
        offset: int = 0,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        """Every package published of a benchmark, withdrawn ones included."""
        return self._evals_request(
            f"/evalsets/{evalset_id}/publications",
            method="GET",
            params={"limit": limit, "offset": offset},
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_publish_package(
        self,
        evalset_id: str,
        *,
        launch_ids: Optional[list[str]] = None,
        report_id: str = "",
        comment_uids: Optional[list[str]] = None,
        decision_uids: Optional[list[str]] = None,
        note: str = "",
        version: Optional[int] = None,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        """Publish a package: the immutable snapshot the leaderboard counts."""
        body: dict[str, Any] = {
            "launch_ids": list(launch_ids or []),
            "report_id": report_id,
            "comment_uids": list(comment_uids or []),
            "decision_uids": list(decision_uids or []),
            "note": note,
        }
        if version is not None:
            body["version"] = version
        return self._evals_request(
            f"/evalsets/{evalset_id}/publications",
            method="POST",
            json_body=body,
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_withdraw_publication(
        self,
        evalset_id: str,
        publication_id: str,
        *,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        """Take a package out of the library; what it holds stays as written."""
        return self._evals_request(
            f"/evalsets/{evalset_id}/publications/{publication_id}",
            method="DELETE",
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_list_experiments(
        self,
        *,
        evalset_id: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if evalset_id:
            params["evalset_id"] = evalset_id
        if status:
            params["status"] = status
        return self._evals_request(
            "/experiments",
            method="GET",
            params=params,
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_create_experiment(
        self,
        *,
        name: str,
        evalset_id: Optional[str] = None,
        description: str = "",
        status: str = "draft",
        config: Optional[dict[str, Any]] = None,
        summary: Optional[dict[str, Any]] = None,
        tags: Optional[list[str]] = None,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        body = {
            "name": name,
            "evalset_id": evalset_id,
            "description": description,
            "status": status,
            "config": config or {},
            "summary": summary or {},
            "tags": tags or [],
        }
        return self._evals_request(
            "/experiments",
            method="POST",
            json_body=body,
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_delete_experiment(
        self,
        experiment_id: str,
        *,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        return self._evals_request(
            f"/experiments/{experiment_id}",
            method="DELETE",
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_list_runs(
        self,
        experiment_id: str,
        *,
        limit: int = 50,
        offset: int = 0,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        return self._evals_request(
            f"/experiments/{experiment_id}/runs",
            method="GET",
            params={"limit": limit, "offset": offset},
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_create_run(
        self,
        experiment_id: str,
        *,
        status: str = "queued",
        started_at: Optional[str] = None,
        ended_at: Optional[str] = None,
        metrics: Optional[dict[str, Any]] = None,
        summary: Optional[dict[str, Any]] = None,
        report: Optional[dict[str, Any]] = None,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "status": status,
            "metrics": metrics or {},
            "summary": summary or {},
            "report": report or {},
        }
        if started_at:
            body["started_at"] = started_at
        if ended_at:
            body["ended_at"] = ended_at
        return self._evals_request(
            f"/experiments/{experiment_id}/runs",
            method="POST",
            json_body=body,
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_get_run(
        self,
        run_id: str,
        *,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        return self._evals_request(
            f"/runs/{run_id}",
            method="GET",
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_delete_run(
        self,
        run_id: str,
        *,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        """Remove a run."""
        return self._evals_request(
            f"/runs/{run_id}",
            method="DELETE",
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_cancel_run(
        self,
        run_id: str,
        *,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        """Stop a run: its execution is stopped and it ends cancelled."""
        return self._evals_request(
            f"/runs/{run_id}/cancel",
            method="POST",
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_list_case_results(
        self,
        run_id: str,
        *,
        limit: int = 500,
        offset: int = 0,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        """What a run made of each case: its status, failure mode and the judge's explanation."""
        return self._evals_request(
            f"/runs/{run_id}/cases",
            method="GET",
            params={"limit": limit, "offset": offset},
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_compare_runs(
        self,
        run_ids: list[str],
        *,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        return self._evals_request(
            "/runs/compare",
            method="POST",
            json_body={"run_ids": run_ids},
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_create_live_event(
        self,
        *,
        target_id: str,
        target_type: str = "agent",
        evaluator_name: Optional[str] = None,
        metric_name: Optional[str] = None,
        value_num: Optional[float] = None,
        label: Optional[str] = None,
        passed: Optional[bool] = None,
        attributes: Optional[dict[str, Any]] = None,
        created_at: Optional[str] = None,
        experiment_id: Optional[str] = None,
        evalset_id: Optional[str] = None,
        case_id: Optional[str] = None,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        """One evaluated event of a live target; bound to an experiment, it is graded and counted."""
        body: dict[str, Any] = {
            "target_id": target_id,
            "target_type": target_type,
            "attributes": attributes or {},
        }
        if evaluator_name is not None:
            body["evaluator_name"] = evaluator_name
        if metric_name is not None:
            body["metric_name"] = metric_name
        if value_num is not None:
            body["value_num"] = value_num
        if label is not None:
            body["label"] = label
        if passed is not None:
            body["passed"] = passed
        if created_at is not None:
            body["created_at"] = created_at
        for key, value in (
            ("experiment_id", experiment_id),
            ("evalset_id", evalset_id),
            ("case_id", case_id),
        ):
            if value:
                body[key] = value
        return self._evals_request(
            "/live/events",
            method="POST",
            json_body=body,
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_list_live_targets(
        self,
        *,
        window: str = "24h",
        limit: int = 50,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        return self._evals_request(
            "/live/targets",
            method="GET",
            params={"window": window, "limit": limit},
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_list_live_events(
        self,
        *,
        target_id: str,
        target_type: str = "agent",
        window: str = "24h",
        evaluator_name: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "target_id": target_id,
            "target_type": target_type,
            "window": window,
            "limit": limit,
            "offset": offset,
        }
        if evaluator_name:
            params["evaluator_name"] = evaluator_name
        return self._evals_request(
            "/live/events",
            method="GET",
            params=params,
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_list_live_alerts(
        self,
        *,
        target_id: Optional[str] = None,
        target_type: Optional[str] = None,
        experiment_id: Optional[str] = None,
        launch_id: Optional[str] = None,
        window: str = "24h",
        limit: int = 50,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        """The alerts the rolling windows raised: failure spikes and drifts."""
        params: dict[str, Any] = {"window": window, "limit": limit}
        for key, value in (
            ("target_id", target_id),
            ("target_type", target_type),
            ("experiment_id", experiment_id),
            ("launch_id", launch_id),
        ):
            if value:
                params[key] = value
        return self._evals_request(
            "/live/alerts",
            method="GET",
            params=params,
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    # --- Launches ---

    def _launch_body(
        self,
        *,
        experiment_ids: list[str],
        run_mode: str,
        config: Optional[dict[str, Any]],
    ) -> dict[str, Any]:
        return {
            "experiment_ids": [
                str(item) for item in experiment_ids if str(item or "").strip()
            ],
            "run_mode": str(run_mode or "batch"),
            "config": dict(config or {}),
        }

    def evals_validate_launch(
        self,
        evalset_id: str,
        *,
        experiment_ids: list[str],
        run_mode: str = "batch",
        config: Optional[dict[str, Any]] = None,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        """The plan of a launch before it is made: estimated duration and
        cost, the compute, and the problems that would stop it. Nothing is
        created.
        """
        return self._evals_request(
            f"/evalsets/{evalset_id}/launches/validate",
            method="POST",
            json_body=self._launch_body(
                experiment_ids=experiment_ids, run_mode=run_mode, config=config
            ),
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_create_launch(
        self,
        evalset_id: str,
        *,
        experiment_ids: list[str],
        run_mode: str = "batch",
        config: Optional[dict[str, Any]] = None,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        """One submission of a benchmark across its experiments: one queued
        run per experiment, executed by the platform. ``config`` carries
        ``concurrency``, ``environment``, ``time_reservation`` (minutes),
        ``request_timeout_seconds``, ``budget`` (credits) and ``retention``.
        """
        return self._evals_request(
            f"/evalsets/{evalset_id}/launches",
            method="POST",
            json_body=self._launch_body(
                experiment_ids=experiment_ids, run_mode=run_mode, config=config
            ),
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_list_launches(
        self,
        *,
        evalset_id: Optional[str] = None,
        status: Optional[str] = None,
        include_archived: bool = False,
        limit: int = 50,
        offset: int = 0,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "limit": limit,
            "offset": offset,
            "include_archived": include_archived,
        }
        if evalset_id:
            params["evalset_id"] = evalset_id
        if status:
            params["status"] = status
        return self._evals_request(
            "/launches",
            method="GET",
            params=params,
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_get_launch(
        self,
        launch_id: str,
        *,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        """The launch and its runs."""
        return self._evals_request(
            f"/launches/{launch_id}",
            method="GET",
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )

    def evals_cancel_launch(
        self,
        launch_id: str,
        *,
        billing_entity_uid: Optional[str] = None,
        account_uid: Optional[str] = None,
    ) -> dict[str, Any]:
        return self._evals_request(
            f"/launches/{launch_id}/cancel",
            method="POST",
            billing_entity_uid=billing_entity_uid,
            account_uid=account_uid,
        )
