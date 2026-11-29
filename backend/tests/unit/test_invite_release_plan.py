"""Synthetic saved-plan projections for the existing invite-g1 deployment guard."""

import json
from copy import deepcopy
from pathlib import Path

import pytest
from test_p4_tools import tool

with pytest.MonkeyPatch.context() as patch:
    patch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "skills" / "p4"))
    guard = tool("invite_release_plan")
ACCOUNT = "123456789012"
PREFIX = "ai-interview-invite-g1"
REGION = "ap-northeast-1"
ARTIFACT = {
    "bucket": "synthetic-artifacts",
    "key": "synthetic.zip",
    "version": "test-only",
    "sha256_base64": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
}


def state(mode):
    limited = mode in {"limited", "legacy"}
    expiry = 0 if mode == "production" else 1796050800
    physical = {
        "group_name": PREFIX,
        "name": "month-end-close",
        "schedule_expression": "at(2026-11-30T15:00:00)",
        "state": "ENABLED" if limited else "DISABLED",
    }
    manifest = {
        "configuration": dict.fromkeys(guard.ENTRY_FLAGS, True),
        "environment": "invite-g1",
        "account_id": ACCOUNT,
        "region": REGION,
        "monitoring_profile": "minimal",
        "artifact": ARTIFACT,
    }
    target = {
        "expires_at": expiry,
        "scheduler_role_arn": f"arn:aws:iam::{ACCOUNT}:role/{PREFIX}-scheduler-runtime",
    }
    if mode != "legacy":
        manifest.update(release_mode=mode, release_expires_at_epoch=expiry)
        target.update(release_mode=mode, closure_enabled=limited)
    lambda_artifact = {field: ARTIFACT[attr] for field, attr in guard.ARTIFACT_FIELDS.items()}
    resources = {
        guard.SCHEDULE: physical,
        guard.EDGE: {
            "code": f"var releaseExpiresAt = {expiry};\nfunction handler() {{}}",
            "publish": True,
        },
        guard.CLOSE: {
            **lambda_artifact,
            "function_name": f"{PREFIX}-close",
            "reserved_concurrent_executions": -1 if limited else 0,
            "environment": [{"variables": {"INTERVIEW_CLOSURE_TARGET": json.dumps(target)}}],
        },
        **{address: {"actions_enabled": True} for address in guard.ALARMS},
    }
    for address in guard.FUNCTIONS:
        variables = {guard.DEADLINE_KEY: str(expiry)}
        if address.endswith('["api"]'):
            variables.update({f"INTERVIEW_{flag.upper()}": "true" for flag in guard.COACHING_FLAGS})
        resources[address] = {
            **lambda_artifact,
            "version": "13",
            "environment": [{"variables": variables}],
        }
    for address, (role, name) in guard.ALIASES.items():
        resources[address] = {
            "name": name,
            "function_name": f"{PREFIX}-{role}",
            "function_version": "13",
        }

    send = {
        "Effect": "Allow",
        "Action": ["sqs:SendMessage"],
        "Resource": [f"arn:aws:sqs:{REGION}:{ACCOUNT}:{PREFIX}-stream-failure"],
    }
    log = {
        "Effect": "Allow",
        "Action": ["logs:CreateLogStream", "logs:PutLogEvents"],
        "Resource": [f"arn:aws:logs:{REGION}:{ACCOUNT}:log-group:/aws/lambda/{PREFIX}-close:*"],
    }
    close_arn = f"arn:aws:lambda:{REGION}:{ACCOUNT}:function:{PREFIX}-close"
    invoke = {"Effect": "Allow", "Action": ["lambda:InvokeFunction"], "Resource": [close_arn]}
    block = [
        {
            "Effect": "Deny",
            "Action": [
                "apigateway:PATCH",
                "lambda:UpdateEventSourceMapping",
                "scheduler:UpdateSchedule",
                "cloudfront:UpdateDistribution",
                "cloudwatch:DeleteAlarms",
            ],
            "Resource": ["*"],
        },
        {
            "Effect": "Deny",
            "Action": ["lambda:InvokeFunction"],
            "Resource": [close_arn, f"{close_arn}:*"],
        },
        {"Effect": "Deny", "Action": ["iam:PassRole"], "Resource": [target["scheduler_role_arn"]]},
    ]
    boundary, runtime, trigger = (
        ([send, log, invoke], [send, log], [send, invoke])
        if limited
        else ([send, log, *block], [send, log], [send])
    )
    for address, statements in zip(guard.POLICIES, (boundary, runtime, trigger), strict=True):
        resources[address] = {"policy": json.dumps({"Statement": statements})}
    return resources, manifest


def plan(old, new):
    before, manifest_before = state(old)
    after, manifest_after = state(new)
    return {
        "format_version": "1.2",
        "terraform_version": "1.14.9",
        "complete": True,
        "errored": False,
        "variables": {
            key: {"value": value}
            for key, value in {
                **dict.fromkeys(guard.FLAGS, True),
                "release_mode": new,
                "account_id": ACCOUNT,
            }.items()
        },
        "output_changes": {
            "manifest": {"before": manifest_before, "after": manifest_after},
            "frontend": {"before": {"enabled": True}, "after": {"enabled": True}},
        },
        "resource_changes": [
            {
                "address": address,
                "mode": "managed",
                "change": {
                    "before": before[address],
                    "after": after[address],
                    "after_unknown": {},
                    "actions": ["update"] if before[address] != after[address] else ["no-op"],
                },
            }
            for address in before
        ],
    }


def change(plan_doc, address):
    return next(
        item["change"] for item in plan_doc["resource_changes"] if item["address"] == address
    )


@pytest.mark.parametrize(
    ("old", "new", "stage"),
    [
        ("legacy", "transition", "A"),
        ("limited", "transition", "A"),
        ("transition", "production", "B"),
        ("production", "production", "routine"),
    ],
)
def test_accepts_forward_only_or_routine_production(old, new, stage):
    assert guard.review(plan(old, new))["stage"] == stage


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("legacy", "production"),
        ("limited", "production"),
        ("transition", "limited"),
        ("production", "limited"),
        ("production", "transition"),
    ],
)
def test_rejects_skipping_or_rollback(old, new):
    with pytest.raises(ValueError, match="InviteModeTransitionRejected"):
        guard.review(plan(old, new))


@pytest.mark.parametrize("flag", guard.FLAGS)
def test_rejects_missing_input_and_business_shutdown(flag):
    document = plan("transition", "production")
    document["variables"][flag]["value"] = False
    with pytest.raises(ValueError, match="InviteBusinessInputChanged"):
        guard.review(document)
    del document["variables"][flag]
    with pytest.raises(ValueError, match="InviteInputsMissing"):
        guard.review(document)


def test_requires_explicit_release_mode():
    document = plan("transition", "production")
    del document["variables"]["release_mode"]
    with pytest.raises(ValueError, match="InviteModeTransitionRejected"):
        guard.review(document)


def test_rejects_plan_b_artifact_switch():
    document = plan("transition", "production")
    after = document["output_changes"]["manifest"]["after"]
    after["artifact"] = ARTIFACT | {"version": "other"}
    with pytest.raises(ValueError, match="InvitePlanBArtifactChanged"):
        guard.review(document)


@pytest.mark.parametrize("address", [guard.SCHEDULE, *guard.ALARMS])
def test_rejects_production_modifications_to_closure_schedule_or_monitoring(address):
    document = plan("transition", "production")
    change(document, address)["actions"] = ["update"]
    with pytest.raises(ValueError, match="InviteUnexpectedPlanAction"):
        guard.review(document)


def test_boundary_must_keep_invoke_denied_and_failure_delivery_scoped():
    document = plan("limited", "transition")
    boundary = change(document, guard.POLICIES[0])["after"]
    policy = json.loads(boundary["policy"])
    policy["Statement"] = [
        statement
        for statement in policy["Statement"]
        if "lambda:InvokeFunction" not in statement["Action"]
    ]
    boundary["policy"] = json.dumps(policy)
    with pytest.raises(ValueError, match="InviteClosurePolicyMismatch"):
        guard.review(document)


def test_plan_b_requires_aliases_to_follow_new_versions():
    document = plan("transition", "production")
    api = change(document, 'module.service.aws_lambda_function.main["api"]')
    api["after"]["version"] = None
    api["after_unknown"]["version"] = True
    api["after_unknown"]["tracing_config"] = [{}]
    with pytest.raises(ValueError, match="InviteAliasVersionMismatch"):
        guard.review(document)
    alias = change(document, 'module.service.aws_lambda_alias.entry["api"]')
    alias.update(actions=["update"], after=deepcopy(alias["after"]))
    alias["after"]["function_version"] = None
    alias["after_unknown"]["function_version"] = True
    assert guard.review(document)["stage"] == "B"


def test_rejects_replacement_and_drift():
    document = plan("limited", "transition")
    document["resource_drift"] = [{"change": {"actions": ["update"]}}]
    with pytest.raises(ValueError, match="InvitePlanIncompleteOrDrifted"):
        guard.review(document)
    document.pop("resource_drift")
    change(document, guard.CLOSE)["actions"] = ["delete", "create"]
    with pytest.raises(ValueError, match="InviteUnexpectedPlanAction"):
        guard.review(document)


def cognito_refresh_plan():
    document = plan("legacy", "transition")
    resource = {"address": guard.COGNITO_POOL, "mode": "managed"}
    before = {"estimated_number_of_users": 1, "name": "unchanged"}
    after = before | {"estimated_number_of_users": 2}
    document["resource_drift"] = [
        {
            **resource,
            "change": {
                "before": before,
                "after": after,
                "after_unknown": {},
                "actions": ["update"],
            },
        }
    ]
    document["resource_changes"].append(
        {
            **resource,
            "change": {"before": after, "after": after, "after_unknown": {}, "actions": ["no-op"]},
        }
    )
    return document


def test_accepts_computed_cognito_estimate_when_pool_is_noop():
    result = guard.review(cognito_refresh_plan())
    assert result["stage"] == "A"
    assert result["read_only_drift"] == 1


@pytest.mark.parametrize(
    "scenario", ["setting", "update", "missing", "unknown", "second-drift", "move"]
)
def test_rejects_other_drift_and_cognito_updates(scenario):
    document = cognito_refresh_plan()
    drift = document["resource_drift"][0]
    pool = change(document, guard.COGNITO_POOL)
    if scenario == "setting":
        drift["change"]["after"]["name"] = "changed"
    elif scenario == "update":
        pool["actions"] = ["update"]
    elif scenario == "missing":
        document["resource_changes"].pop()
    elif scenario == "unknown":
        pool["after_unknown"]["estimated_number_of_users"] = True
    elif scenario == "second-drift":
        document["resource_drift"].append(deepcopy(drift))
    else:
        drift["previous_address"] = "another_pool"
    with pytest.raises(ValueError, match="InvitePlanIncompleteOrDrifted"):
        guard.review(document)


def iam_refresh_plan(old="transition", new="production"):
    document = plan(old, new)
    boundary = f"arn:aws:iam::{ACCOUNT}:policy/{PREFIX}-closure-boundary"
    boundary_change = change(document, guard.POLICIES[0])
    for side in ("before", "after"):
        boundary_change[side]["arn"] = boundary
    document["configuration"] = {"root_module": {"resources": []}}
    document["resource_drift"] = []
    for address, (policy, name, role_name) in guard.CLOSURE_ROLE_POLICIES.items():
        standalone = change(document, policy)
        stationary = {"Version": "2012-10-17", **json.loads(standalone["after"]["policy"])}
        for side in ("before", "after"):
            standalone[side].update(name=name, role=role_name, policy=json.dumps(stationary))
        standalone["actions"] = ["no-op"]
        cached = deepcopy(stationary)
        cached["Statement"].append(
            {
                "Effect": "Allow",
                "Action": ["lambda:InvokeFunction"],
                "Resource": [f"arn:aws:lambda:{REGION}:{ACCOUNT}:function:{PREFIX}-close"],
            }
        )
        refreshed = {
            "id": role_name,
            "name": role_name,
            "permissions_boundary": boundary,
            "inline_policy": [{"name": name, "policy": json.dumps(stationary)}],
        }
        stale = refreshed | {"inline_policy": [{"name": name, "policy": json.dumps(cached)}]}
        identity = {"address": address, "mode": "managed"}
        document["configuration"]["root_module"]["resources"].append(identity | {"expressions": {}})
        document["resource_drift"].append(
            identity
            | {
                "change": {
                    "actions": ["update"],
                    "before": stale,
                    "after": deepcopy(refreshed),
                    "after_unknown": {},
                }
            }
        )
        document["resource_changes"].append(
            identity
            | {
                "change": {
                    "actions": ["no-op"],
                    "before": deepcopy(refreshed),
                    "after": deepcopy(refreshed),
                    "after_unknown": {},
                }
            }
        )
    return document


@pytest.mark.parametrize("include_cognito", [False, True])
def test_accepts_plan_b_refresh_of_both_closure_role_policy_views(include_cognito):
    document = iam_refresh_plan()
    if include_cognito:
        cognito = cognito_refresh_plan()
        document["resource_drift"].extend(cognito["resource_drift"])
        document["resource_changes"].append(cognito["resource_changes"][-1])
    assert guard.review(document)["read_only_drift"] == (3 if include_cognito else 2)


@pytest.mark.parametrize(
    "scenario",
    [
        "one-role",
        "trust",
        "unknown",
        "declared-inline",
        "policy-update",
        "different-policy",
        "extra-inline",
        "wrong-boundary",
        "role-update",
        "third-role",
    ],
)
def test_rejects_iam_changes_outside_plan_b_read_only_refresh(scenario):
    document = iam_refresh_plan()
    first = document["resource_drift"][0]
    drift = first["change"]
    role = change(document, first["address"])
    standalone = change(document, guard.POLICIES[1])
    if scenario == "one-role":
        document["resource_drift"].pop()
    elif scenario == "trust":
        drift["after"]["assume_role_policy"] = "changed"
    elif scenario == "unknown":
        role["after_unknown"]["inline_policy"] = True
    elif scenario == "declared-inline":
        document["configuration"]["root_module"]["resources"][0]["expressions"][
            "inline_policy"
        ] = []
    elif scenario == "policy-update":
        standalone["actions"] = ["update"]
    elif scenario == "different-policy":
        for side in ("before", "after"):
            standalone[side]["policy"] = json.dumps({"Version": "2012-10-17", "Statement": []})
    elif scenario == "extra-inline":
        drift["after"]["inline_policy"].append({"name": "unexpected", "policy": "{}"})
        for side in ("before", "after"):
            role[side] = deepcopy(drift["after"])
    elif scenario == "wrong-boundary":
        for values in (drift["before"], drift["after"], role["before"], role["after"]):
            values["permissions_boundary"] = "different"
    elif scenario == "role-update":
        role["actions"] = ["update"]
    else:
        document["resource_drift"].append(first | {"address": "aws_iam_role.other"})
    with pytest.raises(ValueError, match="InvitePlanIncompleteOrDrifted"):
        guard.review(document)


@pytest.mark.parametrize(("old", "new"), [("limited", "transition"), ("production", "production")])
def test_rejects_closure_role_refresh_outside_plan_b(old, new):
    with pytest.raises(ValueError, match="InvitePlanIncompleteOrDrifted"):
        guard.review(iam_refresh_plan(old, new))
