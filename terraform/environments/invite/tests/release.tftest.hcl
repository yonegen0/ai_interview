mock_provider "aws" {}

# Supply stable service and distribution targets for closure planning.
override_module {
  target          = module.service
  override_during = plan
  outputs = {
    manifest = { environment = "invite-g1" }
    closure_target = {
      api_id             = "synthetic-api"
      mappings           = ["worker-mapping", "stream-mapping"]
      schedule_group     = "ai-interview-invite-g1"
      scheduler_role_arn = "arn:aws:iam::123456789012:role/ai-interview-invite-g1-scheduler-runtime"
      topic              = "arn:aws:sns:ap-northeast-1:123456789012:ai-interview-invite-g1-alarms"
      failure_queue_arn  = "arn:aws:sqs:ap-northeast-1:123456789012:ai-interview-invite-g1-stream-failure"
      alarms             = ["ai-interview-invite-g1-dlq"]
    }
    cognito_user_pool_arn = "arn:aws:cognito-idp:ap-northeast-1:123456789012:userpool/ap-northeast-1_Synthetic"
  }
}

override_module {
  target          = module.frontend
  override_during = plan
  outputs = {
    bucket_name     = "synthetic-invite-web"
    distribution_id = "SYNTHETIC"
    origin          = "https://invite-g1.example.invalid"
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

run "limited_release_contract" {
  command = plan
  assert {
    condition = (
      output.manifest.release_mode == "limited" && output.manifest.release_expires_at_epoch == 1796050800 &&
      aws_scheduler_schedule.closure.state == "ENABLED" &&
      aws_scheduler_schedule.closure.schedule_expression == "at(2026-11-30T15:00:00)" &&
      aws_lambda_function.closure.reserved_concurrent_executions == -1 &&
      jsondecode(aws_lambda_function.closure.environment[0].variables.INTERVIEW_CLOSURE_TARGET).closure_enabled &&
      contains(flatten([for s in jsondecode(aws_iam_role_policy.closure.policy).Statement : s.Action]), "apigateway:PATCH") &&
      contains(flatten([for s in jsondecode(aws_iam_role_policy.closure_trigger.policy).Statement : s.Action]), "lambda:InvokeFunction")
    )
    error_message = "Limited mode must retain its existing deadline, schedule and closure permissions."
  }
}

run "transition_stops_closure_and_preserves_failure_delivery" {
  command = plan
  variables { release_mode = "transition" }
  assert {
    condition = (
      output.manifest.release_mode == "transition" && output.manifest.release_expires_at_epoch == 1796050800 &&
      aws_scheduler_schedule.closure.state == "DISABLED" &&
      aws_scheduler_schedule.closure.schedule_expression == "at(2026-11-30T15:00:00)" &&
      aws_lambda_function.closure.reserved_concurrent_executions == 0 &&
      local.closure_target.release_mode == "transition" && !local.closure_target.closure_enabled && local.closure_target.expires_at == 1796050800
    )
    error_message = "Transition must disable closure and keep the existing access deadline."
  }
  assert {
    condition = (
      length(jsondecode(aws_iam_role_policy.closure.policy).Statement) == 2 &&
      length(jsondecode(aws_iam_role_policy.closure_trigger.policy).Statement) == 1 &&
      toset(flatten([for s in jsondecode(aws_iam_policy.closure_boundary.policy).Statement : s.Action if s.Effect == "Allow"])) == toset(["sqs:SendMessage", "logs:CreateLogStream", "logs:PutLogEvents"]) &&
      toset(flatten([for s in jsondecode(aws_iam_policy.closure_boundary.policy).Statement : s.Action if s.Effect == "Deny"])) == toset(["apigateway:PATCH", "lambda:UpdateEventSourceMapping", "scheduler:UpdateSchedule", "cloudfront:UpdateDistribution", "cloudwatch:DeleteAlarms", "lambda:InvokeFunction", "iam:PassRole"]) &&
      jsondecode(aws_iam_role_policy.closure_trigger.policy).Statement[0].Resource == [module.service.closure_target.failure_queue_arn] &&
      aws_scheduler_schedule.closure.target[0].dead_letter_config[0].arn == module.service.closure_target.failure_queue_arn &&
      aws_scheduler_schedule.closure.target[0].retry_policy[0].maximum_event_age_in_seconds == 60 &&
      aws_scheduler_schedule.closure.target[0].retry_policy[0].maximum_retry_attempts == 0 &&
      aws_lambda_function_event_invoke_config.closure.destination_config[0].on_failure[0].destination == module.service.closure_target.failure_queue_arn &&
      aws_lambda_function_event_invoke_config.closure.maximum_event_age_in_seconds == 3600 &&
      aws_lambda_function_event_invoke_config.closure.maximum_retry_attempts == 2
    )
    error_message = "Disabled closure roles must retain only scoped failure delivery and runtime logging."
  }
}

run "production_removes_only_access_deadline" {
  command = plan
  variables { release_mode = "production" }
  assert {
    condition = (
      output.manifest.release_mode == "production" && output.manifest.release_expires_at_epoch == 0 &&
      local.closure_target.release_mode == "production" && !local.closure_target.closure_enabled && local.closure_target.expires_at == 0 &&
      aws_scheduler_schedule.closure.state == "DISABLED" &&
      aws_scheduler_schedule.closure.schedule_expression == "at(2026-11-30T15:00:00)" &&
      aws_lambda_function.closure.reserved_concurrent_executions == 0 &&
      length(local.closure_disabled_denies) == 3
    )
    error_message = "Production must lift the access deadline while keeping automatic closure disabled."
  }
}
