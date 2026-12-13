resource "azurerm_network_security_group" "runner" {
  name                = "${local.name}-nsg"
  resource_group_name = var.resource_group_name
  location            = var.location
  tags                = local.tags
}
