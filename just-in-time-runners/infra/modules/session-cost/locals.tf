locals {
  evaluated_at   = var.evaluated_at == null ? plantimestamp() : var.evaluated_at
  reserved_cost  = var.estimate.amount * 1.5
  projected_cost = var.month_spend + var.outstanding_spend + local.reserved_cost
}
