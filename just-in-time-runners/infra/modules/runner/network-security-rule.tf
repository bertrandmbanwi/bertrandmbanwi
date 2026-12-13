resource "azurerm_network_security_rule" "deny_inbound" {
  name                        = "DenyAllInbound"
  resource_group_name         = var.resource_group_name
  network_security_group_name = azurerm_network_security_group.runner.name
  priority                    = 100
  direction                   = "Inbound"
  access                      = "Deny"
  protocol                    = "*"
  source_port_range           = "*"
  destination_port_range      = "*"
  source_address_prefix       = "*"
  destination_address_prefix  = "*"
}

resource "azurerm_network_security_rule" "dns" {
  name                        = "AllowAzureDNS"
  resource_group_name         = var.resource_group_name
  network_security_group_name = azurerm_network_security_group.runner.name
  priority                    = 100
  direction                   = "Outbound"
  access                      = "Allow"
  protocol                    = "*"
  source_port_range           = "*"
  destination_port_range      = "53"
  source_address_prefix       = "*"
  destination_address_prefix  = "AzurePlatformDNS"
}

resource "azurerm_network_security_rule" "https" {
  name                        = "AllowInternetHTTPS"
  resource_group_name         = var.resource_group_name
  network_security_group_name = azurerm_network_security_group.runner.name
  priority                    = 200
  direction                   = "Outbound"
  access                      = "Allow"
  protocol                    = "Tcp"
  source_port_range           = "*"
  destination_port_range      = "443"
  source_address_prefix       = "*"
  destination_address_prefix  = "Internet"
}

resource "azurerm_network_security_rule" "deny_outbound" {
  name                        = "DenyOtherOutbound"
  resource_group_name         = var.resource_group_name
  network_security_group_name = azurerm_network_security_group.runner.name
  priority                    = 300
  direction                   = "Outbound"
  access                      = "Deny"
  protocol                    = "*"
  source_port_range           = "*"
  destination_port_range      = "*"
  source_address_prefix       = "*"
  destination_address_prefix  = "*"
}
