mock_provider "azurerm" {
  mock_resource "azurerm_public_ip" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-jit-test/providers/Microsoft.Network/publicIPAddresses/jit-test-ip" }
  }
  mock_resource "azurerm_network_interface" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-jit-test/providers/Microsoft.Network/networkInterfaces/jit-test-nic" }
  }
  mock_resource "azurerm_network_security_group" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-jit-test/providers/Microsoft.Network/networkSecurityGroups/jit-test-nsg" }
  }
}

variables {
  resource_group_name  = "rg-jit-test"
  subnet_id            = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-jit-test/providers/Microsoft.Network/virtualNetworks/jit-test/subnets/runners"
  image_version        = "22.04.202609010" # Synthetic fixture, not a verified Marketplace version.
  admin_ssh_public_key = "ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABAQDCMYmp7+YxnGxorzMDvcURfhVmUNOVU6xgtBlm+T3ohzxxm64Tq+X1r1QfBhyijbAs61OWYPU/ZGxjmHC3I7G7So19mM4Gu2LtZf000P1b0w3HlbyO0aEJYtVAScCInRzPSa8qj4F3i/hM6fZfojJHmOu62qT2P7MgVNqEnBWxrDJvhiYhxHY9CHKO/UbCWcNz9DBbwxxpF8YIAD6xYpw4eBC6QaCy3Vwowlmt6Jq7olOotd7qQ9HRpQu+dHCGoBepGIyNaRf/VLPjgdIfvppuC6+OrJBxyn6p9UlfBV8wKDE+38YLHdKUlSVsE//nJucxkc0+cBz/jEvlGszAXx6z offline-test-only"
  reservation = {
    owner          = "test-owner"
    session_id     = "offline-test"
    reservation_id = "runner-1394100295-123"
    reserved_at    = "2026-09-29T12:00:00Z"
    expires_at     = "2026-09-29T12:45:00Z"
  }
}

run "minimal_vm_and_no_credentials" {
  command = plan
  assert {
    condition = (
      azurerm_linux_virtual_machine.runner.size == "Standard_F1als_v7" &&
      azurerm_linux_virtual_machine.runner.os_disk[0].storage_account_type == "Standard_LRS" &&
      azurerm_linux_virtual_machine.runner.os_disk[0].disk_size_gb == 30 &&
      azurerm_linux_virtual_machine.runner.source_image_reference[0].version == var.image_version &&
      azurerm_linux_virtual_machine.runner.disable_password_authentication &&
      azurerm_linux_virtual_machine.runner.secure_boot_enabled &&
      azurerm_linux_virtual_machine.runner.vtpm_enabled &&
      azurerm_linux_virtual_machine.runner.admin_password == null &&
      azurerm_linux_virtual_machine.runner.custom_data == null &&
      azurerm_linux_virtual_machine.runner.identity[0].type == "SystemAssigned"
    )
    error_message = "Keep the reviewed low-cost VM profile, boot protection and no embedded credentials/startup secrets."
  }
  assert {
    condition = alltrue([
      for tags in [azurerm_linux_virtual_machine.runner.tags, azurerm_network_interface.runner.tags,
      azurerm_public_ip.runner.tags, azurerm_network_security_group.runner.tags] :
      tags.reservation_id == var.reservation.reservation_id && tags.session_id == var.reservation.session_id &&
      tags.expires_at == var.reservation.expires_at && tags.managed_by == "terraform"
    ])
    error_message = "Every taggable owned resource needs the same immutable cleanup identifiers and deadline."
  }
}

run "deny_inbound_and_limit_outbound" {
  command = plan
  assert {
    condition = (
      azurerm_network_security_rule.deny_inbound.direction == "Inbound" &&
      azurerm_network_security_rule.deny_inbound.access == "Deny" &&
      azurerm_network_security_rule.deny_inbound.priority == 100 &&
      azurerm_network_security_rule.deny_inbound.protocol == "*" &&
      azurerm_network_security_rule.deny_inbound.source_address_prefix == "*" &&
      azurerm_network_security_rule.deny_inbound.destination_address_prefix == "*" &&
      azurerm_network_security_rule.deny_inbound.destination_port_range == "*"
    )
    error_message = "Block all unsolicited inbound traffic, including SSH and Azure default VNet allows."
  }
  assert {
    condition = (
      azurerm_network_security_rule.https.access == "Allow" &&
      azurerm_network_security_rule.https.direction == "Outbound" &&
      azurerm_network_security_rule.https.protocol == "Tcp" &&
      azurerm_network_security_rule.https.destination_port_range == "443" &&
      azurerm_network_security_rule.https.destination_address_prefix == "Internet" &&
      azurerm_network_security_rule.dns.destination_address_prefix == "AzurePlatformDNS" &&
      azurerm_network_security_rule.dns.destination_port_range == "53" &&
      azurerm_network_security_rule.deny_outbound.access == "Deny" &&
      azurerm_network_security_rule.deny_outbound.direction == "Outbound" &&
      azurerm_network_security_rule.deny_outbound.destination_address_prefix == "*" &&
      azurerm_network_security_rule.deny_outbound.destination_port_range == "*" &&
      azurerm_network_security_rule.deny_outbound.protocol == "*" &&
      azurerm_network_security_rule.deny_outbound.priority > azurerm_network_security_rule.https.priority &&
      azurerm_network_security_rule.deny_outbound.priority < 65000
    )
    error_message = "Permit public HTTPS and platform DNS ahead of a deny rule overriding Azure default outbound allows."
  }
}

run "owned_network_and_explicit_egress" {
  command = apply
  assert {
    condition = (
      azurerm_public_ip.runner.sku == "Standard" && azurerm_public_ip.runner.allocation_method == "Static" &&
      azurerm_network_interface.runner.ip_configuration[0].public_ip_address_id == azurerm_public_ip.runner.id &&
      azurerm_network_interface.runner.ip_configuration[0].subnet_id == var.subnet_id &&
      azurerm_network_interface_security_group_association.runner.network_security_group_id == azurerm_network_security_group.runner.id &&
      azurerm_network_interface_security_group_association.runner.network_interface_id == azurerm_network_interface.runner.id &&
      azurerm_linux_virtual_machine.runner.network_interface_ids == tolist([azurerm_network_interface.runner.id]) &&
      !azurerm_network_interface.runner.ip_forwarding_enabled
    )
    error_message = "Attach explicit egress and the owned NSG to this VM's NIC; do not own/delete the platform subnet."
  }
}

run "reject_expensive_sku" {
  command = plan
  variables { vm_size = "Standard_D8s_v5" }
  expect_failures = [var.vm_size]
}
run "reject_unreviewed_region" {
  command = plan
  variables { location = "westus" }
  expect_failures = [var.location]
}
run "reject_mutable_image" {
  command = plan
  variables { image_version = "latest" }
  expect_failures = [var.image_version]
}
run "reject_private_key_input" {
  command = plan
  variables { admin_ssh_public_key = "-----BEGIN OPENSSH PRIVATE KEY-----" }
  expect_failures = [var.admin_ssh_public_key]
}
run "reject_extended_lease" {
  command = plan
  variables {
    reservation = {
      owner       = "test-owner", session_id = "offline-test", reservation_id = "runner-1394100295-123",
      reserved_at = "2026-09-29T12:00:00Z", expires_at = "2026-09-29T12:46:00Z"
    }
  }
  expect_failures = [var.reservation]
}
run "reject_missing_owner" {
  command = plan
  variables {
    reservation = {
      owner       = " ", session_id = "offline-test", reservation_id = "runner-1394100295-123",
      reserved_at = "2026-09-29T12:00:00Z", expires_at = "2026-09-29T12:45:00Z"
    }
  }
  expect_failures = [var.reservation]
}
run "reject_invalid_subnet" {
  command = plan
  variables { subnet_id = "arbitrary-resource" }
  expect_failures = [var.subnet_id]
}
run "guest_bootstrap_is_nonsecret_and_unprivileged" {
  command = plan
  variables {
    guest_delivery = {
      host      = "jit-synthetic-worker.azurewebsites.net"
      client_id = "00000000-0000-0000-0000-000000000005"
    }
  }
  assert {
    condition = (
      startswith(base64decode(azurerm_linux_virtual_machine.runner.custom_data), "#cloud-config\n") &&
      length(base64decode(azurerm_linux_virtual_machine.runner.custom_data)) <= 65535 &&
      local.guest_config.users[1].name == "jitrunner" &&
      local.guest_config.users[1].sudo == null &&
      local.guest_config.users[1].lock_passwd &&
      alltrue([for f in local.guest_config.write_files : f.owner == "root:root" && f.permissions == "0444"]) &&
      strcontains(local.guest_config.write_files[5].content, "KillMode=control-group") &&
      strcontains(local.guest_config.write_files[5].content, "NoNewPrivileges=true") &&
      strcontains(local.guest_config.write_files[5].content, "Restart=no") &&
      strcontains(local.guest_config.write_files[5].content, "--expires-at ${var.reservation.expires_at}") &&
      !strcontains(local.guest_config.write_files[5].content, "ACTIONS_RUNNER_INPUT_JITCONFIG") &&
      local.guest_config.apt.primary[0].uri == "https://archive.ubuntu.com/ubuntu"
    )
    error_message = "Bootstrap must be size-bounded, root-controlled, nonsecret and single-use with an unprivileged guest."
  }
}

run "reject_guest_endpoint_argument_injection" {
  command = plan
  variables {
    guest_delivery = { host = "jit-test-worker.azurewebsites.net --bad", client_id = "00000000-0000-0000-0000-000000000005" }
  }
  expect_failures = [var.guest_delivery]
}
