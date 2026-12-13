resource "azurerm_linux_virtual_machine" "runner" {
  name                            = local.name
  computer_name                   = local.name
  resource_group_name             = var.resource_group_name
  location                        = var.location
  size                            = var.vm_size
  admin_username                  = "jitadmin"
  disable_password_authentication = true
  network_interface_ids           = [azurerm_network_interface.runner.id]
  secure_boot_enabled             = true
  vtpm_enabled                    = true
  provision_vm_agent              = true
  patch_mode                      = "ImageDefault"
  priority                        = "Regular"
  custom_data                     = local.guest_custom_data
  tags                            = local.tags

  lifecycle {
    precondition {
      condition     = local.guest_custom_data == null ? true : length(base64decode(local.guest_custom_data)) <= 65535
      error_message = "Guest bootstrap exceeds Azure's custom-data size limit."
    }
  }

  admin_ssh_key {
    username   = "jitadmin"
    public_key = var.admin_ssh_public_key
  }

  os_disk {
    name                 = "${local.name}-os"
    caching              = "ReadWrite"
    storage_account_type = "Standard_LRS"
    disk_size_gb         = 30
  }

  source_image_reference {
    publisher = "Canonical"
    offer     = "0001-com-ubuntu-server-jammy"
    sku       = "22_04-lts-gen2"
    version   = var.image_version
  }

  # Unique principal for future authenticated JIT delivery. No RBAC grants.
  identity {
    type = "SystemAssigned"
  }

  # Do not boot before inbound/outbound protection is fully attached.
  # Reverse dependency order also keeps protection until VM deletion finishes.
  depends_on = [
    azurerm_network_interface_security_group_association.runner,
    azurerm_network_security_rule.deny_inbound,
    azurerm_network_security_rule.dns,
    azurerm_network_security_rule.https,
    azurerm_network_security_rule.deny_outbound,
  ]
}
