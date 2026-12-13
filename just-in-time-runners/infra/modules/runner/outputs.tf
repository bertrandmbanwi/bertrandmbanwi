output "virtual_machine_id" {
  description = "Owned VM resource ID for authenticated recovery inventory."
  value       = azurerm_linux_virtual_machine.runner.id
}

output "principal_id" {
  description = "VM-only principal; no shared identity or Azure role is granted."
  value       = azurerm_linux_virtual_machine.runner.identity[0].principal_id
}

output "resource_name" {
  description = "Deterministic name derived from the immutable reservation."
  value       = local.name
}

output "reservation_id" {
  value = var.reservation.reservation_id
}
