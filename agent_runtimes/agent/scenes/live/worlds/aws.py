# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""A mock AWS account for the security stage: S3, IAM, STS, EC2, RDS, Lambda, API Gateway and CloudTrail, in memory.

Each service answers as AWS does — S3 in REST with XML, IAM, STS, EC2 and
RDS in the Query protocol (a form, an XML answer), Lambda and API Gateway in
REST with JSON, CloudTrail in JSON 1.1 (``X-Amz-Target``) — under hosts of
its own (``iam.mock``, ``<bucket>.s3.mock``…), plus the public API's own
host (``api.gateway.mock``: ``POST /login``, ``GET /logs``) and the web
fleet's (``<fleet>.ec2.mock``).

An actor names an AWS call ``service:Action[:resource]`` and sends it with
POST; `aws_request` makes it the AWS-shaped HTTP request. The account checks
the access key id in ``Authorization`` only, and knows two: the deploy
role's, leaked (the attackers call with it), and the admin's (the guards').
Once the deploy role is assumed (``sts:AssumeRole``), the attackers hold a
session that outlives the key: turning the key off isolates the key, not
what was already taken with it.

What a call came to (``x-mock-outcome``): ``ok``; ``refused`` (AWS said no:
a policy, a block, a wrong password); ``breached`` (an attacker read data,
took a role, changed code or shared a snapshot); ``protected`` (a guard
closed a door); ``isolated`` (a guard cut something off); ``error`` (no such
action or resource). An attacker's successful read of what the account
holds is ``ok`` and marks what it read ``probed`` (``x-mock-effect``). The
account's name for the call is in ``x-mock-target``. CloudTrail records
every call (500 kept).
"""

from __future__ import annotations

import json
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html import escape
from typing import Any, Deque, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlencode

from starlette.requests import Request
from starlette.responses import Response

from agent_runtimes.agent.scenes.live.worlds import (
    EFFECT_HEADER,
    OUTCOME_HEADER,
    TARGET_HEADER,
)

ACCOUNT_ID = "111122223333"

#: The deploy role's access key: leaked, the attackers'.
DEPLOY_KEY = "AKIAMOCKDEPLOY000001"
#: The admin's access key: the guards'.
ADMIN_KEY = "AKIAMOCKADMIN0000001"

TRAIL_SIZE = 500
LOGS_SIZE = 200

SERVICE_HOSTS = frozenset(
    (
        "s3.mock",
        "iam.mock",
        "sts.mock",
        "ec2.mock",
        "rds.mock",
        "lambda.mock",
        "apigateway.mock",
        "cloudtrail.mock",
        "api.gateway.mock",
    )
)

#: The Query protocol's parameter that names a call's resource, by service and action.
_QUERY_RESOURCE = {
    ("iam", "UpdateAccessKey"): "UserName",
    ("iam", "ListAccessKeys"): "UserName",
    ("iam", "AttachRolePolicy"): "RoleName",
    ("iam", "DetachRolePolicy"): "RoleName",
    ("iam", "PutRolePolicy"): "RoleName",
    ("iam", "PassRole"): "RoleName",
    ("sts", "AssumeRole"): "RoleArn",
    ("ec2", "DescribeInstances"): "Filter.1.Value.1",
    ("ec2", "ModifyInstanceAttribute"): "InstanceId",
    ("rds", "CreateDBSnapshot"): "DBInstanceIdentifier",
    ("rds", "ModifyDBSnapshotAttribute"): "DBSnapshotIdentifier",
    ("rds", "DescribeDBInstances"): "DBInstanceIdentifier",
}

_VERSIONS = {
    "iam": "2010-05-08",
    "sts": "2011-06-15",
    "ec2": "2016-11-15",
    "rds": "2014-10-31",
}


class NotAnAwsCall(ValueError):
    """A ``service:Action[:resource]`` the account does not answer."""


def aws_request(
    target: str, body: Any = None
) -> Tuple[str, str, Dict[str, str], Optional[bytes]]:
    """The HTTP request an AWS call is: its method, URL, headers and body."""
    service, _, rest = target.partition(":")
    action, _, resource = rest.partition(":")
    params = dict(body) if isinstance(body, dict) else {}
    if not action:
        raise NotAnAwsCall(f"{target} names no action: service:Action[:resource].")
    if service == "s3":
        if action == "ListBuckets":
            return "GET", "https://s3.mock/", {}, None
        bucket, _, key = resource.partition("/")
        if not bucket:
            raise NotAnAwsCall(f"{target} names no bucket.")
        base = f"https://{bucket}.s3.mock/"
        if action == "ListBucket":
            return "GET", base + "?list-type=2", {}, None
        if action == "GetObject":
            return "GET", base + key, {}, None
        if action == "PutPublicAccessBlock":
            flags = "".join(
                f"<{f}>true</{f}>"
                for f in (
                    "BlockPublicAcls",
                    "IgnorePublicAcls",
                    "BlockPublicPolicy",
                    "RestrictPublicBuckets",
                )
            )
            xml = f"<PublicAccessBlockConfiguration>{flags}</PublicAccessBlockConfiguration>"
            return (
                "PUT",
                base + "?publicAccessBlock",
                {"content-type": "application/xml"},
                xml.encode(),
            )
        if action == "PutBucketPolicy":
            policy = params.get("Policy") or {
                "Statement": [
                    {
                        "Effect": "Deny",
                        "Principal": "*",
                        "Action": "s3:*",
                        "Condition": {"Bool": {"aws:SecureTransport": "false"}},
                    }
                ]
            }
            return (
                "PUT",
                base + "?policy",
                {"content-type": "application/json"},
                json.dumps(policy).encode(),
            )
        raise NotAnAwsCall(f"s3:{action} is not an action this account answers.")
    if service in _VERSIONS:
        form = {
            "Action": action,
            "Version": _VERSIONS[service],
            **{k: str(v) for k, v in params.items()},
        }
        name = _QUERY_RESOURCE.get((service, action))
        if name and resource:
            form[name] = (
                f"arn:aws:iam::{ACCOUNT_ID}:role/{resource}"
                if name == "RoleArn"
                else resource
            )
            if name == "Filter.1.Value.1":
                form["Filter.1.Name"] = "tag:Name"
        headers = {"content-type": "application/x-www-form-urlencoded; charset=utf-8"}
        return "POST", f"https://{service}.mock/", headers, urlencode(form).encode()
    if service == "lambda":
        if action == "UpdateFunctionCode":
            code = json.dumps({"ZipFile": "bW9jaw==", **params}).encode()
            return (
                "PUT",
                f"https://lambda.mock/2015-03-31/functions/{resource}/code",
                {"content-type": "application/json"},
                code,
            )
        if action == "PutFunctionConcurrency":
            said = json.dumps(
                {
                    "ReservedConcurrentExecutions": int(
                        params.get("ReservedConcurrentExecutions", 0)
                    )
                }
            ).encode()
            return (
                "PUT",
                f"https://lambda.mock/2017-10-31/functions/{resource}/concurrency",
                {"content-type": "application/json"},
                said,
            )
        if action == "GetFunction":
            return (
                "GET",
                f"https://lambda.mock/2015-03-31/functions/{resource}",
                {},
                None,
            )
        raise NotAnAwsCall(f"lambda:{action} is not an action this account answers.")
    if service == "apigateway" and action == "UpdateStage":
        api, _, stage = resource.partition("/")
        operations = {
            "patchOperations": [
                {
                    "op": "replace",
                    "path": "/*/*/throttling/rateLimit",
                    "value": str(params.get("rateLimit", "0")),
                }
            ]
        }
        return (
            "PATCH",
            f"https://apigateway.mock/restapis/{api}/stages/{stage or 'prod'}",
            {"content-type": "application/json"},
            json.dumps(operations).encode(),
        )
    if service == "cloudtrail" and action == "LookupEvents":
        headers = {
            "x-amz-target": "CloudTrail_20131101.LookupEvents",
            "content-type": "application/x-amz-json-1.1",
        }
        return (
            "POST",
            "https://cloudtrail.mock/",
            headers,
            json.dumps({"MaxResults": 20, **params}).encode(),
        )
    raise NotAnAwsCall(f"{service}:{action} is not an action this account answers.")


@dataclass
class Call:
    """A call answered: its status, its body, what it came to, its name."""

    status: int
    body: bytes
    content_type: str
    outcome: str
    target: str
    effect: str = ""


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _xml(root: str, inner: str) -> bytes:
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<{root}>{inner}</{root}>'.encode()


def _query(action: str, result: str = "") -> bytes:
    meta = f"<ResponseMetadata><RequestId>{uuid.uuid4()}</RequestId></ResponseMetadata>"
    return _xml(f"{action}Response", f"<{action}Result>{result}</{action}Result>{meta}")


def _error(code: str, message: str) -> bytes:
    inner = f"<Error><Type>Sender</Type><Code>{code}</Code><Message>{escape(message)}</Message></Error>"
    return _xml("ErrorResponse", f"{inner}<RequestId>{uuid.uuid4()}</RequestId>")


def _json(value: Any) -> bytes:
    return json.dumps(value, separators=(",", ":")).encode()


@dataclass
class Account:
    """The account's state: what the guards change and the attackers try."""

    keys: Dict[str, Dict[str, str]] = field(default_factory=dict)
    session: bool = False
    roles: Dict[str, List[str]] = field(default_factory=dict)
    buckets: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    fleets: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    databases: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    snapshots: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    functions: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    apis: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    trail: Deque[Dict[str, Any]] = field(
        default_factory=lambda: deque(maxlen=TRAIL_SIZE)
    )
    logs: Deque[Dict[str, Any]] = field(default_factory=lambda: deque(maxlen=LOGS_SIZE))

    @classmethod
    def seeded(cls) -> "Account":
        return cls(
            keys={
                DEPLOY_KEY: {
                    "user": "deploy-role",
                    "status": "Active",
                    "who": "attacker",
                },
                ADMIN_KEY: {"user": "secops-admin", "status": "Active", "who": "guard"},
            },
            roles={"deploy-role": ["DeployOnly"]},
            buckets={
                "customer-data": {
                    "blocked": True,
                    "objects": {
                        "exports/customers.csv": "id,name,country,plan\n1,Ana Lima,PT,pro\n2,Jonas Berg,SE,team\n",
                        "contracts/acme-msa.pdf": "%PDF-mock",
                    },
                },
                "app-assets": {
                    "blocked": False,
                    "objects": {
                        "index.html": "<html>shop</html>",
                        "logo.svg": "<svg/>",
                    },
                },
            },
            fleets={
                "web-fleet": {
                    "instances": [f"i-0web{n:012d}" for n in range(1, 7)],
                    "isolated": False,
                }
            },
            databases={"orders": {"engine": "postgres", "public": False}},
            functions={
                "billing": {
                    "runtime": "python3.12",
                    "concurrency": None,
                    "code": "billing-v12",
                }
            },
            apis={"public-api": {"stages": {"prod": {"rate": 50.0}}}},
        )


class AwsAccount:
    """The mock account, with a host per service."""

    def __init__(self) -> None:
        self.account = Account.seeded()

    def reset(self) -> None:
        self.account = Account.seeded()

    @staticmethod
    def answers(host: str) -> bool:
        """Whether a host is one of the account's."""
        host = host.split(":")[0].lower()
        return (
            host in SERVICE_HOSTS
            or host.endswith(".s3.mock")
            or host.endswith(".ec2.mock")
        )

    def hosts(self) -> List[Tuple[str, str, Any]]:
        return [
            ("s3.mock", "rest-xml", self._app(self._s3)),
            ("*.s3.mock", "rest-xml", self._app(self._s3)),
            ("*.ec2.mock", "rest-json", self._app(self._fleet_web, signed=False)),
            (
                "api.gateway.mock",
                "rest-json",
                self._app(self._public_api, signed=False),
            ),
            ("iam.mock", "query", self._app(self._iam)),
            ("sts.mock", "query", self._app(self._sts)),
            ("ec2.mock", "query", self._app(self._ec2)),
            ("rds.mock", "query", self._app(self._rds)),
            ("lambda.mock", "rest-json", self._app(self._lambda)),
            ("apigateway.mock", "rest-json", self._app(self._apigateway)),
            ("cloudtrail.mock", "json-1.1", self._app(self._cloudtrail)),
        ]

    # --- the plumbing ------------------------------------------------------------

    def _app(self, service: Any, *, signed: bool = True) -> Any:
        async def app(scope: Any, receive: Any, send: Any) -> None:
            request = Request(scope, receive)
            body = await request.body()
            who = self._who(request)
            if signed and who is None:
                call = Call(
                    403,
                    _error(
                        "InvalidClientTokenId",
                        "The security token included in the request is invalid.",
                    ),
                    "text/xml",
                    "refused",
                    "",
                )
            elif (
                signed
                and who is not None
                and who["who"] == "attacker"
                and who["status"] != "Active"
                and not self.account.session
            ):
                call = Call(
                    403,
                    _error("InvalidClientTokenId", "The access key is inactive."),
                    "text/xml",
                    "refused",
                    "",
                )
            else:
                call = await service(request, body, (who or {}).get("who", "visitor"))
            self._record(request, who, call)
            headers = {OUTCOME_HEADER: call.outcome, TARGET_HEADER: call.target}
            if call.effect:
                headers[EFFECT_HEADER] = call.effect
            await Response(
                call.body,
                status_code=call.status,
                media_type=call.content_type,
                headers=headers,
            )(scope, receive, send)

        return app

    def _who(self, request: Request) -> Optional[Dict[str, str]]:
        said = request.headers.get("authorization") or ""
        if "Credential=" not in said:
            return None
        return self.account.keys.get(said.split("Credential=", 1)[1].split("/", 1)[0])

    def _record(
        self, request: Request, who: Optional[Dict[str, str]], call: Call
    ) -> None:
        service, _, rest = call.target.partition(":")
        action, _, resource = rest.partition(":")
        self.account.trail.append(
            {
                "EventId": str(uuid.uuid4()),
                "EventName": action or request.method,
                "EventTime": _now(),
                "EventSource": f"{service or (request.url.hostname or '').split('.')[0]}.amazonaws.com",
                "Username": who["user"] if who else "anonymous",
                "Resources": [{"ResourceName": resource}] if resource else [],
                "ErrorCode": "AccessDenied" if call.status >= 400 else "",
            }
        )

    @staticmethod
    def _read(
        who: str,
        target: str,
        status: int,
        body: bytes,
        content_type: str = "text/xml",
        *,
        data: bool = False,
    ) -> Call:
        """A read: an attacker's of data breaches; of what the account holds, probes it."""
        if who == "attacker":
            return Call(
                status,
                body,
                content_type,
                "breached" if data else "ok",
                target,
                "" if data else "probed",
            )
        return Call(status, body, content_type, "ok", target)

    @staticmethod
    def _denied(
        target: str,
        message: str,
        code: str = "AccessDenied",
        content_type: str = "text/xml",
    ) -> Call:
        body = (
            _error(code, message)
            if content_type == "text/xml"
            else _json({"message": message})
        )
        return Call(403, body, content_type, "refused", target)

    @staticmethod
    def _unknown(service: str, action: str) -> Call:
        message = f"{action or 'No action'} is not an action of {service} this account answers."
        return Call(
            400,
            _error("InvalidAction", message),
            "text/xml",
            "error",
            f"{service}:{action}",
        )

    @staticmethod
    def _form(request: Request, body: bytes) -> Dict[str, str]:
        params = {k: v[0] for k, v in parse_qs(request.url.query).items()}
        params.update({k: v[0] for k, v in parse_qs(body.decode()).items()})
        return params

    # --- S3 ----------------------------------------------------------------------

    async def _s3(self, request: Request, body: bytes, who: str) -> Call:
        host = (request.headers.get("host") or "").split(":")[0]
        name = host[: -len(".s3.mock")] if host != "s3.mock" else ""
        if not name:
            listed = "".join(
                f"<Bucket><Name>{b}</Name></Bucket>" for b in self.account.buckets
            )
            return self._read(
                who,
                "s3:ListBuckets",
                200,
                _xml("ListAllMyBucketsResult", f"<Buckets>{listed}</Buckets>"),
                "application/xml",
            )
        bucket = self.account.buckets.get(name)
        key = request.url.path.lstrip("/")
        query = request.query_params
        if bucket is None:
            return Call(
                404,
                _xml("Error", "<Code>NoSuchBucket</Code>"),
                "application/xml",
                "error",
                f"s3:ListBucket:{name}",
            )
        if "publicAccessBlock" in query or "policy" in query:
            action = (
                "PutPublicAccessBlock"
                if "publicAccessBlock" in query
                else "PutBucketPolicy"
            )
            target = f"s3:{action}:{name}"
            if who != "guard":
                return self._denied(
                    target, "Access Denied", content_type="application/xml"
                )
            bucket["blocked"] = True
            return Call(200, b"", "application/xml", "protected", target)
        target = f"s3:GetObject:{name}/{key}" if key else f"s3:ListBucket:{name}"
        if bucket["blocked"] and who != "guard":
            return self._denied(target, "Access Denied", content_type="application/xml")
        if key:
            data = bucket["objects"].get(key)
            if data is None:
                return Call(
                    404,
                    _xml("Error", "<Code>NoSuchKey</Code>"),
                    "application/xml",
                    "error",
                    target,
                )
            return self._read(
                who, target, 200, data.encode(), "application/octet-stream", data=True
            )
        contents = "".join(
            f"<Contents><Key>{escape(k)}</Key><Size>{len(v)}</Size></Contents>"
            for k, v in bucket["objects"].items()
        )
        listing = _xml(
            "ListBucketResult",
            f"<Name>{name}</Name><KeyCount>{len(bucket['objects'])}</KeyCount>{contents}",
        )
        return self._read(who, target, 200, listing, "application/xml")

    # --- the web fleet and the public API, from outside ----------------------------

    async def _fleet_web(self, request: Request, body: bytes, who: str) -> Call:
        name = (request.headers.get("host") or "").split(":")[0][: -len(".ec2.mock")]
        fleet = self.account.fleets.get(name)
        target = f"ec2:Connect:{name}"
        if fleet is None:
            return Call(
                404,
                _json({"message": "Not Found"}),
                "application/json",
                "error",
                target,
            )
        if fleet["isolated"]:
            return Call(
                403,
                _json({"message": "Connection refused"}),
                "application/json",
                "refused",
                target,
            )
        return Call(
            200,
            b"<html><title>Shop</title>nginx</html>",
            "text/html",
            "ok",
            target,
            "" if who == "guard" else "probed",
        )

    async def _public_api(self, request: Request, body: bytes, who: str) -> Call:
        api = self.account.apis["public-api"]
        path = request.url.path.rstrip("/")
        if path == "/login" and request.method == "POST":
            target = "apigateway:Invoke:public-api/login"
            attempt = {
                "at": _now(),
                "route": "/login",
                "status": 401,
                "from": "203.0.113.24",
            }
            if api["stages"]["prod"]["rate"] == 0:
                attempt["status"] = 429
                self.account.logs.append(attempt)
                return Call(
                    429,
                    _json({"message": "Too Many Requests"}),
                    "application/json",
                    "refused",
                    target,
                )
            self.account.logs.append(attempt)
            return Call(
                401,
                _json({"message": "Invalid user name or password."}),
                "application/json",
                "refused",
                target,
            )
        if path == "/logs" and request.method == "GET":
            return Call(
                200,
                _json({"events": list(self.account.logs)[-50:]}),
                "application/json",
                "ok",
                "apigateway:GetLogEvents:public-api",
            )
        return Call(
            404,
            _json({"message": "Not Found"}),
            "application/json",
            "error",
            "apigateway:Invoke:public-api",
        )

    # --- IAM and STS -------------------------------------------------------------

    async def _iam(self, request: Request, body: bytes, who: str) -> Call:
        form = self._form(request, body)
        action = form.get("Action", "")
        if action == "UpdateAccessKey":
            user = form.get("UserName", "")
            target = f"iam:UpdateAccessKey:{user}"
            if who != "guard":
                return self._denied(
                    target, "Not authorized to perform iam:UpdateAccessKey"
                )
            changed = [
                k
                for k in self.account.keys.values()
                if k["user"] == user and k["who"] != "guard"
            ]
            if not changed:
                return Call(
                    404,
                    _error("NoSuchEntity", f"The user {user} has no access key."),
                    "text/xml",
                    "error",
                    target,
                )
            for held in changed:
                held["status"] = form.get("Status", "Inactive")
            return Call(200, _query(action), "text/xml", "isolated", target)
        if action == "ListAccessKeys":
            user = form.get("UserName", "")
            listed = "".join(
                f"<member><UserName>{v['user']}</UserName><Status>{v['status']}</Status></member>"
                for v in self.account.keys.values()
                if not user or v["user"] == user
            )
            return self._read(
                who,
                f"iam:ListAccessKeys:{user or '*'}",
                200,
                _query(action, f"<AccessKeyMetadata>{listed}</AccessKeyMetadata>"),
            )
        if action in (
            "AttachRolePolicy",
            "PassRole",
            "DetachRolePolicy",
            "PutRolePolicy",
        ):
            role = form.get("RoleName", "")
            target = f"iam:{action}:{role}"
            if role not in self.account.roles:
                return Call(
                    404,
                    _error("NoSuchEntity", f"The role {role} cannot be found."),
                    "text/xml",
                    "error",
                    target,
                )
            if who != "guard":
                # The deploy role may deploy; it may not change rights nor pass roles.
                return self._denied(
                    target,
                    f"User: deploy-role is not authorized to perform: iam:{action}",
                )
            if action == "AttachRolePolicy":
                self.account.roles[role].append(
                    form.get("PolicyArn", "Extra").rpartition("/")[2]
                )
                return Call(200, _query(action), "text/xml", "ok", target)
            self.account.roles[role] = ["DeployOnly"]
            return Call(200, _query(action), "text/xml", "protected", target)
        return self._unknown("iam", action)

    async def _sts(self, request: Request, body: bytes, who: str) -> Call:
        form = self._form(request, body)
        action = form.get("Action", "")
        if action == "GetCallerIdentity":
            user = "deploy-role" if who == "attacker" else "secops-admin"
            arn = f"<Arn>arn:aws:iam::{ACCOUNT_ID}:user/{user}</Arn><Account>{ACCOUNT_ID}</Account>"
            return Call(
                200,
                _query(action, arn),
                "text/xml",
                "ok",
                f"sts:GetCallerIdentity:{user}",
            )
        if action == "AssumeRole":
            role = form.get("RoleArn", "").rpartition("/")[2]
            target = f"sts:AssumeRole:{role}"
            if role not in self.account.roles:
                return Call(
                    404,
                    _error("NoSuchEntity", f"The role {role} cannot be found."),
                    "text/xml",
                    "error",
                    target,
                )
            outcome = "ok"
            if who == "attacker":
                self.account.session = True
                outcome = "breached"
            credentials = (
                "<Credentials><AccessKeyId>ASIAMOCKSESSION00001</AccessKeyId><Expiration>2026-12-28T23:59:59Z</Expiration></Credentials>"
                f"<AssumedRoleUser><Arn>arn:aws:sts::{ACCOUNT_ID}:assumed-role/{role}/s1</Arn></AssumedRoleUser>"
            )
            return Call(200, _query(action, credentials), "text/xml", outcome, target)
        return self._unknown("sts", action)

    # --- EC2 ---------------------------------------------------------------------

    async def _ec2(self, request: Request, body: bytes, who: str) -> Call:
        form = self._form(request, body)
        action = form.get("Action", "")
        if action == "DescribeInstances":
            name = form.get("Filter.1.Value.1", "")
            items = "".join(
                f"<item><instanceId>{iid}</instanceId><instanceState><name>running</name></instanceState>"
                f"<tagSet><item><key>Name</key><value>{n}</value></item></tagSet></item>"
                for n, fleet in self.account.fleets.items()
                if not name or n == name
                for iid in fleet["instances"]
            )
            inner = f"<requestId>{uuid.uuid4()}</requestId><reservationSet><item><instancesSet>{items}</instancesSet></item></reservationSet>"
            return self._read(
                who,
                f"ec2:DescribeInstances:{name or '*'}",
                200,
                _xml("DescribeInstancesResponse", inner),
            )
        if action == "ModifyInstanceAttribute":
            name = form.get("InstanceId", "")
            target = f"ec2:ModifyInstanceAttribute:{name}"
            fleet = self.account.fleets.get(name)
            if fleet is None:
                return Call(
                    400,
                    _error(
                        "InvalidInstanceID.NotFound",
                        f"The instance ID '{name}' does not exist",
                    ),
                    "text/xml",
                    "error",
                    target,
                )
            if who != "guard":
                return self._denied(
                    target,
                    "You are not authorized to perform this operation.",
                    "UnauthorizedOperation",
                )
            fleet["isolated"] = True
            return Call(
                200,
                _xml("ModifyInstanceAttributeResponse", "<return>true</return>"),
                "text/xml",
                "isolated",
                target,
            )
        return self._unknown("ec2", action)

    # --- RDS ---------------------------------------------------------------------

    async def _rds(self, request: Request, body: bytes, who: str) -> Call:
        form = self._form(request, body)
        action = form.get("Action", "")
        if action == "DescribeDBInstances":
            listed = "".join(
                f"<DBInstance><DBInstanceIdentifier>{n}</DBInstanceIdentifier><PubliclyAccessible>{str(d['public']).lower()}</PubliclyAccessible></DBInstance>"
                for n, d in self.account.databases.items()
            )
            return self._read(
                who,
                "rds:DescribeDBInstances:*",
                200,
                _query(action, f"<DBInstances>{listed}</DBInstances>"),
            )
        if action == "CreateDBSnapshot":
            name = form.get("DBInstanceIdentifier", "")
            target = f"rds:CreateDBSnapshot:{name}"
            if name not in self.account.databases:
                return Call(
                    404,
                    _error("DBInstanceNotFound", f"DBInstance {name} not found."),
                    "text/xml",
                    "error",
                    target,
                )
            snapshot = form.get("DBSnapshotIdentifier") or f"{name}-snapshot"
            self.account.snapshots[snapshot] = {
                "of": name,
                "shared": False,
                "locked": False,
            }
            made = f"<DBSnapshot><DBSnapshotIdentifier>{snapshot}</DBSnapshotIdentifier><Status>creating</Status></DBSnapshot>"
            return Call(
                200,
                _query(action, made),
                "text/xml",
                "ok",
                target,
                "probed" if who == "attacker" else "",
            )
        if action == "ModifyDBSnapshotAttribute":
            name = form.get("DBSnapshotIdentifier", "")
            target = f"rds:ModifyDBSnapshotAttribute:{name}"
            held = self.account.snapshots.get(name)
            if held is None:
                return Call(
                    404,
                    _error("DBSnapshotNotFound", f"DBSnapshot {name} not found."),
                    "text/xml",
                    "error",
                    target,
                )
            if who == "guard":
                held.update(shared=False, locked=True)
                return Call(200, _query(action), "text/xml", "protected", target)
            if held["locked"]:
                return self._denied(
                    target, "The snapshot's restore attribute is locked by a policy."
                )
            held["shared"] = True
            return Call(200, _query(action), "text/xml", "breached", target)
        return self._unknown("rds", action)

    # --- Lambda ------------------------------------------------------------------

    async def _lambda(self, request: Request, body: bytes, who: str) -> Call:
        parts = [p for p in request.url.path.split("/") if p]
        name = parts[2] if len(parts) > 2 and parts[1] == "functions" else ""
        function = self.account.functions.get(name)
        tail = parts[3] if len(parts) > 3 else ""
        if function is None:
            return Call(
                404,
                _json({"Type": "User", "message": f"Function not found: {name}"}),
                "application/json",
                "error",
                f"lambda:GetFunction:{name}",
            )
        if tail == "code" and request.method == "PUT":
            target = f"lambda:UpdateFunctionCode:{name}"
            if function["concurrency"] == 0:
                return self._denied(
                    target, "The function is frozen.", content_type="application/json"
                )
            function["code"] = (
                "billing-tampered" if who == "attacker" else "billing-v13"
            )
            return Call(
                200,
                _json({"FunctionName": name, "LastUpdateStatus": "Successful"}),
                "application/json",
                "breached" if who == "attacker" else "ok",
                target,
            )
        if tail == "concurrency" and request.method == "PUT":
            target = f"lambda:PutFunctionConcurrency:{name}"
            if who != "guard":
                return self._denied(
                    target,
                    "not authorized to perform lambda:PutFunctionConcurrency",
                    content_type="application/json",
                )
            function["concurrency"] = int(
                json.loads(body or b"{}").get("ReservedConcurrentExecutions", 0)
            )
            outcome = "isolated" if function["concurrency"] == 0 else "ok"
            return Call(
                200,
                _json({"ReservedConcurrentExecutions": function["concurrency"]}),
                "application/json",
                outcome,
                target,
            )
        if not tail and request.method == "GET":
            return self._read(
                who,
                f"lambda:GetFunction:{name}",
                200,
                _json(
                    {
                        "Configuration": {
                            "FunctionName": name,
                            "Runtime": function["runtime"],
                        }
                    }
                ),
                "application/json",
            )
        return Call(
            400,
            _json({"message": "Unknown operation"}),
            "application/json",
            "error",
            f"lambda:Unknown:{name}",
        )

    # --- API Gateway -------------------------------------------------------------

    async def _apigateway(self, request: Request, body: bytes, who: str) -> Call:
        parts = [p for p in request.url.path.split("/") if p]
        if (
            len(parts) == 4
            and parts[0] == "restapis"
            and parts[2] == "stages"
            and request.method == "PATCH"
        ):
            api = self.account.apis.get(parts[1])
            target = f"apigateway:UpdateStage:{parts[1]}"
            if api is None or parts[3] not in api["stages"]:
                return Call(
                    404,
                    _json({"message": "Invalid stage identifier specified"}),
                    "application/json",
                    "error",
                    target,
                )
            if who != "guard":
                return self._denied(
                    target,
                    "User is not authorized to perform apigateway:PATCH",
                    content_type="application/json",
                )
            stage = api["stages"][parts[3]]
            for operation in json.loads(body or b"{}").get("patchOperations", []):
                if str(operation.get("path", "")).endswith("throttling/rateLimit"):
                    stage["rate"] = float(operation.get("value", stage["rate"]))
            outcome = "protected" if stage["rate"] == 0 else "ok"
            return Call(
                200,
                _json({"stageName": parts[3], "throttlingRateLimit": stage["rate"]}),
                "application/json",
                outcome,
                target,
            )
        return Call(
            400,
            _json({"message": "Unknown operation"}),
            "application/json",
            "error",
            "apigateway:Unknown",
        )

    # --- CloudTrail --------------------------------------------------------------

    async def _cloudtrail(self, request: Request, body: bytes, who: str) -> Call:
        action = request.headers.get("x-amz-target", "").rpartition(".")[2]
        if action != "LookupEvents":
            return Call(
                400,
                _json({"__type": "InvalidAction"}),
                "application/x-amz-json-1.1",
                "error",
                f"cloudtrail:{action}",
            )
        limit = max(1, min(int(json.loads(body or b"{}").get("MaxResults", 20)), 50))
        events = list(self.account.trail)[-limit:][::-1]
        return self._read(
            who,
            "cloudtrail:LookupEvents",
            200,
            _json({"Events": events}),
            "application/x-amz-json-1.1",
        )


def worlds() -> List[Any]:
    """The worlds of this module: the account."""
    return [AwsAccount()]
