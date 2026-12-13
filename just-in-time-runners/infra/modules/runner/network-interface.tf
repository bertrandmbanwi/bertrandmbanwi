resource "azurerm_network_interface" "runner" {
  name                           = "${local.name}-nic"
  resource_group_name            = var.resource_group_name
  location                       = var.location
  ip_forwarding_enabled          = false
  accelerated_networking_enabled = false
  tags                           = local.tags

  ip_configuration {
    name                          = "runner"
    subnet_id                     = var.subnet_id
    private_ip_address_allocation = "Dynamic"
    public_ip_address_id          = azurerm_public_ip.runner.id
  }
}
