output "reserved_cost" {
  description = "Session estimate including 50% contingency; not a guaranteed final bill."
  value       = local.reserved_cost

  precondition {
    condition     = var.policy.live_deployment_enabled
    error_message = "Live deployment is disabled. Owner approval and live prerequisites are required."
  }
  precondition {
    condition = try(
      var.policy.monthly_budget > 0 && var.policy.session_budget > 0 &&
      var.policy.session_budget <= var.policy.monthly_budget &&
      contains(["USD"], var.policy.currency), false
    )
    error_message = "Set approved positive monthly/session budgets in USD before a live run."
  }
  precondition {
    condition = (
      var.estimate.currency == var.policy.currency &&
      var.estimate.region == var.policy.approved_region &&
      var.estimate.complete && length(var.estimate.unpriced_items) == 0
    )
    error_message = "A complete estimate in the approved currency/region is required; unpriced items block deployment."
  }
  precondition {
    condition = try(
      timecmp(var.estimate.created_at, local.evaluated_at) <= 0 &&
      timecmp(timeadd(var.estimate.created_at, "24h"), local.evaluated_at) > 0,
      false
    )
    error_message = "The estimate must be no more than 24 hours old and cannot be future-dated."
  }
  precondition {
    condition = try(
      timecmp(var.session_expires_at, local.evaluated_at) > 0 &&
      timecmp(var.session_expires_at, timeadd(local.evaluated_at, "2h")) <= 0,
      false
    )
    error_message = "The session must expire within two hours and must not already be expired."
  }
  precondition {
    condition = try(
      var.billing_month == formatdate("YYYY-MM", local.evaluated_at), false
    )
    error_message = "Spend and outstanding reservations must belong to the current UTC calendar month."
  }
  precondition {
    condition     = try(var.month_spend + var.outstanding_spend < var.policy.monthly_budget * 0.8, false)
    error_message = "Stop new sessions at 80% of the monthly allowance and review remaining exposure."
  }
  precondition {
    condition = try(
      local.reserved_cost <= var.policy.session_budget &&
      local.projected_cost <= var.policy.monthly_budget, false
    )
    error_message = "The estimate plus contingency exceeds the session or remaining monthly allowance."
  }
}
