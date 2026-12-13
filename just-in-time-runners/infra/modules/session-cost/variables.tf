variable "policy" {
  description = "Owner-approved configuration. Extra keys in config/cost-gates.json are ignored by this object type."
  type = object({
    live_deployment_enabled = bool
    currency                = optional(string)
    monthly_budget          = optional(number)
    session_budget          = optional(number)
    approved_region         = optional(string)
  })
  nullable = false
}

variable "estimate" {
  description = "Reviewed whole-session estimate before contingency, covering Azure and GitHub usage."
  type = object({
    amount         = number
    currency       = string
    region         = string
    created_at     = string
    complete       = bool
    unpriced_items = list(string)
  })
  nullable = false

  validation {
    condition     = var.estimate.amount > 0 && can(formatdate("YYYY-MM-DD", var.estimate.created_at))
    error_message = "Estimate amount must be positive and created_at must be an RFC3339 timestamp."
  }
}

variable "month_spend" {
  description = "Recorded spend for billing_month, in the policy currency."
  type        = number
  nullable    = false

  validation {
    condition     = var.month_spend >= 0
    error_message = "Recorded spend cannot be negative."
  }
}

variable "outstanding_spend" {
  description = "Reserved spend not yet reconciled with billing, including already-deleted runners."
  type        = number
  nullable    = false

  validation {
    condition     = var.outstanding_spend >= 0
    error_message = "Outstanding reserved spend cannot be negative."
  }
}

variable "billing_month" {
  description = "UTC calendar month YYYY-MM for both spend totals."
  type        = string
}

variable "session_expires_at" {
  description = "Fixed session expiry; retrying must preserve the original deadline."
  type        = string
}

variable "evaluated_at" {
  description = "Test clock override. Live callers must omit this and use Terraform's plan timestamp."
  type        = string
  default     = null

  validation {
    condition     = var.evaluated_at == null ? true : can(formatdate("YYYY-MM-DD", var.evaluated_at))
    error_message = "Clock override must be null or an RFC3339 timestamp."
  }
}
