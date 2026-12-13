variable "resource_group_name" {
  description = "Existing project resource group; owned by the platform state."
  type        = string
}

variable "subnet_id" {
  description = "Existing dedicated runner subnet; no NAT, custom DNS, or overriding route. Platform state owns it."
  type        = string
  validation {
    condition     = can(regex("(?i)^/subscriptions/[^/]+/resourceGroups/[^/]+/providers/Microsoft.Network/virtualNetworks/[^/]+/subnets/[^/]+$", var.subnet_id))
    error_message = "An Azure subnet resource ID is required."
  }
}

variable "location" {
  description = "Pilot region; a change requires a new priced decision."
  type        = string
  default     = "eastus2"
  validation {
    condition     = var.location == "eastus2"
    error_message = "The pilot is restricted to East US 2."
  }
}

variable "vm_size" {
  description = "Candidate smoke-test SKU, not an approved purchase or general build capacity."
  type        = string
  default     = "Standard_F1als_v7"
  validation {
    condition     = var.vm_size == "Standard_F1als_v7"
    error_message = "Only the F1als v7 smoke-test candidate is implemented; reprice and review any change."
  }
}

variable "image_version" {
  description = "Exact reviewed Ubuntu 22.04 Gen2 Marketplace version; discover and verify before live use."
  type        = string
  validation {
    condition     = can(regex("^[0-9]+\\.[0-9]+\\.[0-9]+$", var.image_version))
    error_message = "Use an exact numeric image version; latest is not allowed."
  }
}

variable "admin_ssh_public_key" {
  description = "Public SSH key only. No private key is generated/stored by Terraform; all inbound traffic is denied."
  type        = string
  validation {
    condition     = can(regex("^ssh-(rsa|ed25519) [A-Za-z0-9+/=]+( [^\n]*)?$", var.admin_ssh_public_key))
    error_message = "Supply an OpenSSH RSA or Ed25519 public key, never a private key."
  }
}

variable "reservation" {
  description = "Immutable reservation ownership and lease. Tags aid discovery; they do not enforce expiry."
  type = object({
    owner          = string
    session_id     = string
    reservation_id = string
    reserved_at    = string
    expires_at     = string
  })
  validation {
    condition = (
      length(trimspace(var.reservation.owner)) > 0 &&
      can(regex("^[a-z0-9-]{1,40}$", var.reservation.session_id)) &&
      can(regex("^runner-[1-9][0-9]*-[1-9][0-9]*$", var.reservation.reservation_id)) &&
      try(timecmp(var.reservation.expires_at, var.reservation.reserved_at) > 0 &&
      timecmp(var.reservation.expires_at, timeadd(var.reservation.reserved_at, "45m")) <= 0, false)
    )
    error_message = "Provide owner/session/reservation metadata and an RFC3339 lease greater than zero and at most 45 minutes."
  }
}
variable "guest_delivery" {
  type        = object({ host = string, client_id = string })
  default     = null
  description = "Reviewed nonsecret worker endpoint and API audience; null means no guest bootstrap."
  validation {
    condition = var.guest_delivery == null ? true : (
      can(regex("^jit-[a-z0-9-]{1,50}-worker(-[a-z0-9]{1,32}\\.[a-z0-9-]{1,32})?\\.azurewebsites\\.net$", var.guest_delivery.host)) &&
      can(regex("^[0-9a-f]{8}-([0-9a-f]{4}-){3}[0-9a-f]{12}$", var.guest_delivery.client_id))
    )
    error_message = "Use a reviewed worker Azure hostname and API UUID; URLs, credentials and extra arguments are forbidden."
  }
}
