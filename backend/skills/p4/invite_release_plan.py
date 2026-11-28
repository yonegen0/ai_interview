"""Review a hash-pinned invite-g1 saved plan without contacting AWS or printing plan data."""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

from toolchain_compatibility import unknown

PREFIX = "ai-interview-invite-g1"
EXPIRY = 1796050800
MODES = {
    ("limited", "transition"): "A",
    ("transition", "production"): "B",
    ("production", "production"): "routine",
}
ENTRY_FLAGS = ("api_enabled", "worker_enabled", "streams_enabled", "scheduler_enabled")
COACHING_FLAGS = ("coaching_followup_review_enabled", "coaching_overall_rubric_v2_enabled")
FLAGS = (*ENTRY_FLAGS, "frontend_enabled", *COACHING_FLAGS)
FUNCTIONS = {
    f'module.service.aws_lambda_function.main["{role}"]'
    for role in ("api", "admin", "worker", "dispatcher")
}
ALIASES = {
    f'module.service.aws_lambda_alias.entry["{key}"]': (role, name)
    for key, role, name in (
        ("api", "api", "live"),
        ("admin", "admin", "live"),
        ("worker", "worker", "live"),
        ("streams", "dispatcher", "streams"),
        ("recovery", "dispatcher", "recovery"),
    )
}
ALARMS = {
    'module.service.aws_cloudwatch_metric_alarm.lambda["worker-Errors"]',
    'module.service.aws_cloudwatch_metric_alarm.minimal["CriticalFailure"]',
    'module.service.aws_cloudwatch_metric_alarm.minimal["RecoveryHeartbeat"]',
    "module.service.aws_cloudwatch_metric_alarm.minimal_dlq[0]",
    "module.service.aws_cloudwatch_metric_alarm.api_5xx[0]",
}
CLOSE = "aws_lambda_function.closure"
SCHEDULE = "aws_scheduler_schedule.closure"
EDGE = "module.frontend.aws_cloudfront_function.routes"
COGNITO_POOL = "module.service.aws_cognito_user_pool.main"
COGNITO_ESTIMATE = "estimated_number_of_users"
POLICIES = (
    "aws_iam_policy.closure_boundary",
    "aws_iam_role_policy.closure",
    "aws_iam_role_policy.closure_trigger",
)
ARTIFACT_FIELDS = {
    "s3_bucket": "bucket",
    "s3_key": "key",
    "s3_object_version": "version",
    "source_code_hash": "sha256_base64",
}
LAMBDA_COMPUTED = {
    "code_sha256",
    "last_modified",
    "source_code_size",
    "version",
    "qualified_arn",
    "qualified_invoke_arn",
}
DEADLINE_KEY = "INTERVIEW_RELEASE_EXPIRES_AT"


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise ValueError(reason)


def env(resources: dict, address: str, side: str) -> dict:
    return resources[address][side]["environment"][0]["variables"]


def expected_updates(stage: str) -> dict[str, set]:
    lambda_fields = LAMBDA_COMPUTED | ({"environment"} if stage == "B" else ARTIFACT_FIELDS.keys())
    allowed = dict.fromkeys(FUNCTIONS, lambda_fields) | dict.fromkeys(ALIASES, {"function_version"})
    if stage == "A":
        allowed.update(dict.fromkeys(POLICIES, {"policy"}))
        allowed[SCHEDULE] = {"state"}
        allowed[CLOSE] = lambda_fields | {"environment", "reserved_concurrent_executions"}
    elif stage == "B":
        allowed[EDGE] = {"code", "etag", "live_stage_etag", "status"}
        allowed[CLOSE] = {"environment", "last_modified"}
    else:
        allowed[CLOSE] = lambda_fields
    return allowed


def allowed_refresh_drift(plan: dict) -> bool:
    drift = plan.get("resource_drift", [])
    if not drift:
        return True
    if len(drift) != 1 or drift[0].get("address") != COGNITO_POOL:
        return False

    item = drift[0]
    change = item["change"]
    before, after = change["before"], change["after"]
    if (
        item["mode"] != "managed"
        or "previous_address" in item
        or item.get("deposed")
        or change.get("importing")
        or change["actions"] != ["update"]
        or unknown(change["after_unknown"])
        or not all(type(values.get(COGNITO_ESTIMATE)) is int for values in (before, after))
        or min(before[COGNITO_ESTIMATE], after[COGNITO_ESTIMATE]) < 0
        or before == after
        or before | {COGNITO_ESTIMATE: after[COGNITO_ESTIMATE]} != after
    ):
        return False

    # Cognito reports this estimate during refresh. The saved plan must leave the pool untouched.
    return any(
        entry["address"] == COGNITO_POOL
        and entry["mode"] == "managed"
        and entry["change"]["actions"] == ["no-op"]
        and entry["change"]["before"] == entry["change"]["after"] == after
        and not unknown(entry["change"]["after_unknown"])
        for entry in plan["resource_changes"]
    )


def review(plan: dict) -> dict:
    require(
        plan["format_version"].split(".")[0] == "1"
        and plan["terraform_version"] == "1.14.9"
        and plan["complete"] is True
        and plan["errored"] is False
        and allowed_refresh_drift(plan)
        and not plan.get("deferred_changes")
        and not plan.get("action_invocations")
        and not plan.get("deferred_action_invocations"),
        "InvitePlanIncompleteOrDrifted",
    )
    inputs = {key: item["value"] for key, item in plan["variables"].items()}
    require(all(type(inputs.get(flag)) is bool for flag in FLAGS), "InviteInputsMissing")
    output = plan["output_changes"]["manifest"]
    before, after = output["before"], output["after"]
    for manifest in (before, after):
        require(
            manifest["environment"] == "invite-g1"
            and manifest["region"] == "ap-northeast-1"
            and manifest["account_id"] == inputs["account_id"]
            and manifest["monitoring_profile"] == "minimal",
            "InviteManifestMismatch",
        )
    old_mode = before.get("release_mode", "limited")
    new_mode = after["release_mode"]
    stage = MODES.get((old_mode, new_mode))
    require(
        stage is not None and new_mode == inputs.get("release_mode"), "InviteModeTransitionRejected"
    )
    old_expiry = 0 if old_mode == "production" else EXPIRY
    expiry = 0 if new_mode == "production" else EXPIRY
    require(
        before.get("release_expires_at_epoch", old_expiry) == old_expiry
        and after["release_expires_at_epoch"] == expiry,
        "InviteExpiryMismatch",
    )
    require(stage != "B" or before["artifact"] == after["artifact"], "InvitePlanBArtifactChanged")
    front = plan["output_changes"]["frontend"]
    for flag in ENTRY_FLAGS:
        require(
            before["configuration"][flag] is inputs[flag]
            and after["configuration"][flag] is inputs[flag],
            "InviteBusinessInputChanged",
        )
    require(
        front["before"]["enabled"] is inputs["frontend_enabled"]
        and front["after"]["enabled"] is inputs["frontend_enabled"],
        "InviteBusinessInputChanged",
    )

    allowed = expected_updates(stage)
    resources = {}
    updates = 0
    for item in plan["resource_changes"]:
        address, change = item["address"], item["change"]
        require(
            address not in resources
            and "previous_address" not in item
            and not item.get("deposed")
            and not change.get("importing"),
            "InviteAddressChanged",
        )
        if item["mode"] == "data" and change["actions"] == ["no-op"]:
            continue
        require(item["mode"] == "managed", "InviteUnexpectedPlanAction")
        resources[address] = change
        actions = change["actions"]
        if actions == ["no-op"]:
            continue
        require(actions == ["update"] and address in allowed, "InviteUnexpectedPlanAction")
        prior, planned = change["before"], change["after"]
        unknown_fields = {key for key, marker in change["after_unknown"].items() if unknown(marker)}
        changed = {
            key for key in prior.keys() | planned.keys() if prior.get(key) != planned.get(key)
        }
        require(changed | unknown_fields <= allowed[address], "InviteUnexpectedAttributeChange")
        updates += 1

    require(ALARMS <= resources.keys(), "InviteMonitoringMissing")
    for side, mode, epoch, manifest in (
        ("before", old_mode, old_expiry, before),
        ("after", new_mode, expiry, after),
    ):
        validate_resources(resources, inputs, side, mode, epoch, manifest)
    require(
        resources[EDGE]["after"]["code"].partition("\n")[2]
        == resources[EDGE]["before"]["code"].partition("\n")[2],
        "InviteEdgeRewriteChanged",
    )
    for address in FUNCTIONS:
        prior = env(resources, address, "before")
        planned = env(resources, address, "after")
        require(prior | {DEADLINE_KEY: str(expiry)} == planned, "InviteBusinessEnvironmentChanged")
    targets = [
        json.loads(env(resources, CLOSE, side)["INTERVIEW_CLOSURE_TARGET"])
        for side in ("before", "after")
    ]
    require(
        env(resources, CLOSE, "before").keys()
        == env(resources, CLOSE, "after").keys()
        == {"INTERVIEW_CLOSURE_TARGET"},
        "InviteClosureEnvironmentChanged",
    )
    lifecycle_keys = {"release_mode", "closure_enabled", "expires_at"}
    require(
        {key: value for key, value in targets[0].items() if key not in lifecycle_keys}
        == {key: value for key, value in targets[1].items() if key not in lifecycle_keys},
        "InviteClosureTargetsChanged",
    )
    return {
        "stage": stage,
        "release_mode": new_mode,
        "release_expires_at_epoch": expiry,
        "updates": updates,
        "read_only_drift": len(plan.get("resource_drift", [])),
        "creates": 0,
        "deletes": 0,
        "replacements": 0,
    }


def validate_resources(
    resources: dict, inputs: dict, side: str, mode: str, epoch: int, manifest: dict
) -> None:
    limited = mode == "limited"
    schedule = resources[SCHEDULE][side]
    function = resources[CLOSE][side]
    target = json.loads(env(resources, CLOSE, side)["INTERVIEW_CLOSURE_TARGET"])
    mark = target.get("release_mode")
    flag = target.get("closure_enabled")
    legacy = side == "before" and limited and "release_mode" not in manifest
    require(
        schedule["group_name"] == PREFIX
        and schedule["name"] == "month-end-close"
        and schedule["schedule_expression"] == "at(2026-11-30T15:00:00)"
        and schedule["state"] == ("ENABLED" if limited else "DISABLED")
        and function["function_name"] == f"{PREFIX}-close"
        and function["reserved_concurrent_executions"] == (-1 if limited else 0)
        and target["expires_at"] == epoch
        and ((mark == mode and flag is limited) or (legacy and mark is None and flag is None)),
        "InviteClosureStateMismatch",
    )
    require(
        resources[EDGE][side]["publish"] is True
        and resources[EDGE][side]["code"].startswith(f"var releaseExpiresAt = {epoch};\n"),
        "InviteEdgeExpiryMismatch",
    )
    for address, (role, name) in ALIASES.items():
        function = resources[f'module.service.aws_lambda_function.main["{role}"]']
        alias = resources[address]
        version = function[side].get("version")
        follows_function = (
            version is None
            and side == "after"
            and function["after_unknown"].get("version") is True
            and alias["after_unknown"].get("function_version") is True
        ) or (
            isinstance(version, str)
            and version.isdecimal()
            and alias[side]["function_version"] == version
        )
        require(
            alias[side]["function_name"] == f"{PREFIX}-{role}"
            and alias[side]["name"] == name
            and not alias[side].get("routing_config")
            and follows_function,
            "InviteAliasVersionMismatch",
        )
    for address in FUNCTIONS:
        require(
            env(resources, address, side)[DEADLINE_KEY] == str(epoch), "InviteLambdaExpiryMismatch"
        )
    for flag in COACHING_FLAGS:
        require(
            env(resources, 'module.service.aws_lambda_function.main["api"]', side)[
                f"INTERVIEW_{flag.upper()}"
            ]
            == str(inputs[flag]).lower(),
            "InviteBusinessInputChanged",
        )
    for address in FUNCTIONS | {CLOSE}:
        require(
            all(
                resources[address][side][field] == manifest["artifact"][key]
                for field, key in ARTIFACT_FIELDS.items()
            ),
            "InviteArtifactMismatch",
        )
    if not limited:
        disabled_policies(resources, side, target, inputs["account_id"])


def disabled_policies(resources: dict, side: str, target: dict, account: str) -> None:
    send = ("sqs:SendMessage", f"arn:aws:sqs:ap-northeast-1:{account}:{PREFIX}-stream-failure")
    log_arn = f"arn:aws:logs:ap-northeast-1:{account}:log-group:/aws/lambda/{PREFIX}-close:*"
    runtime = {send, ("logs:CreateLogStream", log_arn), ("logs:PutLogEvents", log_arn)}
    close_arn = f"arn:aws:lambda:ap-northeast-1:{account}:function:{PREFIX}-close"
    denies = {
        (action, "*")
        for action in (
            "apigateway:PATCH",
            "lambda:UpdateEventSourceMapping",
            "scheduler:UpdateSchedule",
            "cloudfront:UpdateDistribution",
            "cloudwatch:DeleteAlarms",
        )
    } | {
        ("lambda:InvokeFunction", close_arn),
        ("lambda:InvokeFunction", close_arn + ":*"),
        ("iam:PassRole", target["scheduler_role_arn"]),
    }
    for address, allow, deny in zip(
        POLICIES, (runtime, runtime, {send}), (denies, set(), set()), strict=True
    ):
        statements = json.loads(resources[address][side]["policy"])["Statement"]
        actual = set()
        for statement in statements:
            require(
                statement.keys() == {"Effect", "Action", "Resource"}, "InviteClosurePolicyMismatch"
            )
            actual.update(
                (statement["Effect"], action, resource)
                for action in statement["Action"]
                for resource in statement["Resource"]
            )
        require(
            actual == {("Allow", *pair) for pair in allow} | {("Deny", *pair) for pair in deny},
            "InviteClosurePolicyMismatch",
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--sha256", required=True)
    args = parser.parse_args()
    try:

        def digest():
            with args.plan.open("rb") as stream:
                return hashlib.file_digest(stream, "sha256").hexdigest()

        require(digest() == args.sha256, "InviteSavedPlanHashMismatch")
        raw = subprocess.run(
            ["terraform", "show", "-json", str(args.plan.resolve())],
            capture_output=True,
            check=True,
        ).stdout
        require(digest() == args.sha256, "InviteSavedPlanHashMismatch")
        result = review(json.loads(raw))
    except (
        OSError,
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        AttributeError,
        subprocess.SubprocessError,
    ) as error:
        reason = (
            str(error)
            if type(error) is ValueError
            and str(error).isalnum()
            and str(error).startswith("Invite")
            else "InvitePlanUnreadable"
        )
        parser.exit(1, reason + "\n")
    print(json.dumps({"plan_sha256": args.sha256, **result}))


if __name__ == "__main__":
    main()
