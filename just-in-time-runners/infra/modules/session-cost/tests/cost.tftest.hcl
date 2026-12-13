variables {
  policy = {
    live_deployment_enabled = true
    currency                = "USD"
    monthly_budget          = 5
    session_budget          = 1
    approved_region         = "eastus2"
  }
  estimate = {
    amount         = 0.50
    currency       = "USD"
    region         = "eastus2"
    created_at     = "2026-10-01T11:00:00Z"
    complete       = true
    unpriced_items = []
  }
  month_spend        = 1
  outstanding_spend  = 0.50
  billing_month      = "2026-10"
  evaluated_at       = "2026-10-01T12:00:00Z"
  session_expires_at = "2026-10-01T14:00:00Z"
}

run "reserve_estimate_with_contingency" {
  command = plan
  assert {
    condition     = output.reserved_cost == 0.75
    error_message = "Reserve the full estimate plus 50% contingency."
  }
}

run "reject_disabled" {
  command = plan
  variables {
    policy = {
      live_deployment_enabled = false
      currency                = "USD"
      monthly_budget          = 5
      session_budget          = 1
      approved_region         = "eastus2"
    }
  }
  expect_failures = [output.reserved_cost]
}

run "reject_unset_budget" {
  command = plan
  variables {
    policy = {
      live_deployment_enabled = true
      currency                = "USD"
      monthly_budget          = null
      session_budget          = null
      approved_region         = "eastus2"
    }
  }
  expect_failures = [output.reserved_cost]
}

run "reject_unsupported_currency" {
  command = plan
  variables {
    policy = {
      live_deployment_enabled = true
      currency                = "EUR"
      monthly_budget          = 5
      session_budget          = 1
      approved_region         = "eastus2"
    }
  }
  expect_failures = [output.reserved_cost]
}

run "reject_unpriced" {
  command = plan
  variables {
    estimate = {
      amount         = 0.50
      currency       = "USD"
      region         = "eastus2"
      created_at     = "2026-10-01T11:00:00Z"
      complete       = true
      unpriced_items = ["storage"]
    }
  }
  expect_failures = [output.reserved_cost]
}

run "reject_incomplete" {
  command = plan
  variables {
    estimate = {
      amount         = 0.50
      currency       = "USD"
      region         = "eastus2"
      created_at     = "2026-10-01T11:00:00Z"
      complete       = false
      unpriced_items = []
    }
  }
  expect_failures = [output.reserved_cost]
}

run "reject_wrong_region" {
  command = plan
  variables {
    estimate = {
      amount         = 0.50
      currency       = "USD"
      region         = "westus"
      created_at     = "2026-10-01T11:00:00Z"
      complete       = true
      unpriced_items = []
    }
  }
  expect_failures = [output.reserved_cost]
}

run "reject_wrong_currency" {
  command = plan
  variables {
    estimate = {
      amount         = 0.50
      currency       = "EUR"
      region         = "eastus2"
      created_at     = "2026-10-01T11:00:00Z"
      complete       = true
      unpriced_items = []
    }
  }
  expect_failures = [output.reserved_cost]
}

run "reject_stale_estimate" {
  command = plan
  variables {
    estimate = {
      amount         = 0.50
      currency       = "USD"
      region         = "eastus2"
      created_at     = "2026-09-30T12:00:00Z"
      complete       = true
      unpriced_items = []
    }
  }
  expect_failures = [output.reserved_cost]
}

run "reject_future_estimate" {
  command = plan
  variables {
    estimate = {
      amount         = 0.50
      currency       = "USD"
      region         = "eastus2"
      created_at     = "2026-10-01T12:01:00Z"
      complete       = true
      unpriced_items = []
    }
  }
  expect_failures = [output.reserved_cost]
}

run "reject_over_session_cap" {
  command = plan
  variables {
    estimate = {
      amount         = 0.70
      currency       = "USD"
      region         = "eastus2"
      created_at     = "2026-10-01T11:00:00Z"
      complete       = true
      unpriced_items = []
    }
  }
  expect_failures = [output.reserved_cost]
}

run "reject_over_monthly_cap" {
  command = plan
  variables {
    policy = {
      live_deployment_enabled = true
      currency                = "USD"
      monthly_budget          = 2
      session_budget          = 1
      approved_region         = "eastus2"
    }
  }
  expect_failures = [output.reserved_cost]
}

run "reject_expired" {
  command = plan
  variables {
    session_expires_at = "2026-10-01T12:00:00Z"
  }
  expect_failures = [output.reserved_cost]
}

run "reject_long_session" {
  command = plan
  variables {
    session_expires_at = "2026-10-01T14:00:01Z"
  }
  expect_failures = [output.reserved_cost]
}

run "reject_old_billing_month" {
  command = plan
  variables {
    billing_month = "2026-09"
  }
  expect_failures = [output.reserved_cost]
}

run "reject_eighty_percent" {
  command = plan
  variables {
    month_spend = 3.50
  }
  expect_failures = [output.reserved_cost]
}

run "reject_negative_spend" {
  command = plan
  variables {
    month_spend = -1
  }
  expect_failures = [var.month_spend]
}

run "reject_negative_reservation" {
  command = plan
  variables {
    outstanding_spend = -1
  }
  expect_failures = [var.outstanding_spend]
}

run "repository_configuration_respects_disabled_switch" {
  command = plan
  variables {
    policy = merge(jsondecode(file("../../../config/cost-gates.json")), {
      live_deployment_enabled = false
    })
  }
  expect_failures = [output.reserved_cost]
}
