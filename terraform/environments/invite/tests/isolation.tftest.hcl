mock_provider "aws" {
  override_during = plan
  mock_resource "aws_secretsmanager_secret" {
    defaults = { arn = "arn:aws:secretsmanager:ap-northeast-1:123456789012:secret:ai-interview-invite-g1-claude-Abc123" }
  }
  mock_resource "aws_cognito_user_pool" {
    defaults = { id = "ap-northeast-1_InviteSynthetic", arn = "arn:aws:cognito-idp:ap-northeast-1:123456789012:userpool/ap-northeast-1_InviteSynthetic" }
  }
  mock_resource "aws_iam_policy" {
    defaults = { arn = "arn:aws:iam::123456789012:policy/ai-interview-invite-g1-runtime-boundary" }
  }
}
variables {
  account_id                         = "123456789012"
  deployment_role_arn                = "arn:aws:iam::123456789012:role/approved-deployer"
  anthropic_workspace_id             = "wrkspc_InviteSynthetic"
  artifact_bucket                    = "synthetic-artifacts"
  artifact_key                       = "lambda/invite/app.zip"
  artifact_version                   = "synthetic-version"
  artifact_sha256_base64             = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
  ses_email                          = "sender@example.invalid"
  ses_identity_arn                   = "arn:aws:ses:ap-northeast-1:123456789012:identity/sender@example.invalid"
  alarm_email                        = "alarm@example.invalid"
  cors_origins                       = ["https://invite.example.invalid"]
  monthly_budget_usd                 = 10
  release_mode                       = "limited"
  api_enabled                        = false
  worker_enabled                     = false
  streams_enabled                    = false
  scheduler_enabled                  = false
  frontend_enabled                   = false
  coaching_followup_review_enabled   = false
  coaching_overall_rubric_v2_enabled = false
}
run "closed_generation" {
  command = plan
  assert {
    condition = (
      output.manifest.environment == "invite-g1" &&
      output.manifest.table_name == "ai-interview-invite-g1-main" &&
      !output.manifest.configuration.api_enabled && !output.manifest.configuration.worker_enabled &&
      !output.manifest.configuration.streams_enabled && !output.manifest.configuration.scheduler_enabled &&
      !output.frontend.enabled && length(aws_iam_role_policy.legacy_quarantine) == 0
    )
    error_message = "New generation must be independent and closed without touching legacy by default."
  }
  assert {
    condition = (
      jsondecode(aws_secretsmanager_secret_policy.claude.policy).Statement[0].Effect == "Deny" &&
      jsondecode(aws_secretsmanager_secret_policy.claude.policy).Statement[0].Condition.ArnNotEquals["aws:PrincipalArn"] == [local.worker_role] &&
      output.manifest.worker_ai_environment["INTERVIEW_ANTHROPIC_MONTHLY_USER_LIMIT"] == "100" &&
      output.manifest.worker_ai_environment["INTERVIEW_ANTHROPIC_MONTHLY_GLOBAL_LIMIT"] == "2000"
    )
    error_message = "Only the generation Worker can read the new secret, with bounded shared quota."
  }
  assert {
    condition = alltrue([for s in jsondecode(aws_iam_policy.runtime_boundary.policy).Statement :
      alltrue([for r in s.Resource : r == "*" || strcontains(r, "ai-interview-invite-g1") || r == module.service.cognito_user_pool_arn])
    ])
    error_message = "The new runtime boundary cannot authorize legacy data or AI providers."
  }
}
run "legacy_runtime_cannot_administer_isolation" {
  command = plan
  variables { deployment_role_arn = "arn:aws:iam::123456789012:role/ai-interview-dev-worker-runtime" }
  expect_failures = [var.deployment_role_arn]
}
run "http_origin_rejected" {
  command = plan
  variables { cors_origins = ["http://localhost:3000"] }
  expect_failures = [var.cors_origins]
}
run "enable_without_quarantine_rejected" {
  command = plan
  variables { api_enabled = true }
  expect_failures = [var.legacy_quarantine_enabled]
}
run "quarantine_has_no_legacy_data_mutation" {
  command = plan
  variables {
    legacy_quarantine_enabled   = true
    legacy_preservation_enabled = true
  }
  assert {
    condition = length(aws_iam_role_policy.legacy_quarantine) == 5 && alltrue([
      for p in aws_iam_role_policy.legacy_quarantine :
      jsondecode(p.policy).Statement[0].Effect == "Deny" &&
      contains(jsondecode(p.policy).Statement[0].Action, "bedrock:*") &&
      contains(jsondecode(p.policy).Statement[0].Action, "sts:AssumeRole")
    ])
    error_message = "Quarantine must deny legacy side effects and credential acquisition for all five roles."
  }
  assert {
    condition = alltrue([for p in aws_iam_role_policy.legacy_quarantine :
      jsondecode(p.policy).Statement[1].NotResource == local.legacy_archive_arn &&
      jsondecode(p.policy).Statement[2].NotAction == "sqs:SendMessage"
    ])
    error_message = "Quarantine must preserve native async SendMessage while denying receive/delete/redrive."
  }
}
run "preservation_can_precede_quarantine" {
  command = plan
  variables { legacy_preservation_enabled = true }
  assert {
    condition = (
      length(aws_iam_role_policy.legacy_quarantine) == 0 &&
      length(aws_iam_role_policy.legacy_preservation_delivery) == 4 &&
      length(aws_sqs_queue.legacy_archive) == 1 &&
      aws_sqs_queue.legacy_archive[0].message_retention_seconds == 1209600 &&
      alltrue([for p in aws_iam_role_policy.legacy_preservation_delivery :
        jsondecode(p.policy).Statement[0].Action == ["sqs:SendMessage"] &&
        jsondecode(p.policy).Statement[0].Resource == local.legacy_archive_arn
      ]) && !output.manifest.configuration.worker_enabled
    )
    error_message = "Prepare only archive and send permissions, without stopping legacy or enabling invite."
  }
}
run "quarantine_without_preservation_rejected" {
  command = plan
  variables { legacy_quarantine_enabled = true }
  expect_failures = [var.legacy_quarantine_enabled]
}
run "confirmed_native_async_target" {
  command = plan
  variables {
    legacy_preservation_enabled = true
    legacy_async_targets = {
      worker_live = { function_name = "ai-interview-dev-worker", qualifier = "live" }
    }
  }
  assert {
    condition = (
      aws_lambda_function_event_invoke_config.legacy_preservation["worker_live"].maximum_retry_attempts == 0 &&
      aws_lambda_function_event_invoke_config.legacy_preservation["worker_live"].destination_config[0].on_failure[0].destination == local.legacy_archive_arn &&
      length(aws_iam_role_policy.legacy_quarantine) == 0
    )
    error_message = "Native failures must be retained without retrying legacy jobs or freezing before verification."
  }
}
run "new_worker_cannot_be_legacy_target" {
  command = plan
  variables {
    legacy_preservation_enabled = true
    legacy_async_targets = {
      wrong = { function_name = "ai-interview-invite-g1-worker", qualifier = "live" }
    }
  }
  expect_failures = [var.legacy_async_targets]
}
run "cors_uses_its_own_distribution" {
  command = plan
  # Hosting has its own module tests; bind this root test to its output contract.
  override_module {
    target = module.frontend
    outputs = {
      bucket_name     = "synthetic-invite-web"
      distribution_id = "SYNTHETIC"
      origin          = "https://invite-g1.example.invalid"
      enabled         = false
    }
  }
  variables { cors_origins = [] }
  assert {
    condition     = output.manifest.configuration.cors_origins == tolist([output.frontend.origin])
    error_message = "First closed deployment must use its real CloudFront origin without placeholders or localhost."
  }
}
run "duplicate_legacy_qualifiers_rejected" {
  command = plan
  variables {
    legacy_preservation_enabled = true
    legacy_async_targets = {
      first = { function_name = "ai-interview-dev-worker", qualifier = "" }
      same  = { function_name = "ai-interview-dev-worker", qualifier = "$LATEST" }
    }
  }
  expect_failures = [var.legacy_async_targets]
}

run "admin_cognito_boundary_scope" {
  command = plan
  assert {
    condition = length([for s in jsondecode(aws_iam_policy.runtime_boundary.policy).Statement : s
      if try(
        s.Effect == "Allow" &&
        toset(s.Action) == toset(["cognito-idp:ListUsers", "cognito-idp:AdminUpdateUserAttributes"]) &&
        s.Resource == [module.service.cognito_user_pool_arn] &&
        s.Condition.ArnEquals["aws:PrincipalArn"] == "arn:aws:iam::123456789012:role/ai-interview-invite-g1-admin-runtime",
        false
      )
    ]) == 1
    error_message = "Only the ADMIN runtime and this existing pool may receive Cognito permissions."
  }
}

run "invalid_release_mode" {
  command = plan
  variables { release_mode = "prod" }
  expect_failures = [var.release_mode]
}
