output "resource_group_name" {
  description = "Resource group containing the platform baseline."
  value       = azurerm_resource_group.main.name
}

output "container_registry_login_server" {
  description = "ACR login server used for image push and AKS pull."
  value       = azurerm_container_registry.main.login_server
}

output "aks_cluster_name" {
  description = "AKS cluster name."
  value       = azurerm_kubernetes_cluster.main.name
}

output "aks_oidc_issuer_url" {
  description = "OIDC issuer URL used by workload identity federation."
  value       = azurerm_kubernetes_cluster.main.oidc_issuer_url
}

output "key_vault_uri" {
  description = "Key Vault URI for application secrets."
  value       = azurerm_key_vault.main.vault_uri
}

output "storage_account_url" {
  description = "Blob endpoint for the document storage account."
  value       = azurerm_storage_account.main.primary_blob_endpoint
}

output "service_bus_namespace" {
  description = "Service Bus namespace hostname."
  value       = "${azurerm_servicebus_namespace.main.name}.servicebus.windows.net"
}

output "search_endpoint" {
  description = "Azure AI Search service endpoint."
  value       = "https://${azurerm_search_service.main.name}.search.windows.net"
}

output "openai_endpoint" {
  description = "Azure OpenAI endpoint."
  value       = azurerm_cognitive_account.openai.endpoint
}

output "document_intelligence_endpoint" {
  description = "Azure Document Intelligence endpoint."
  value       = azurerm_cognitive_account.document_intelligence.endpoint
}

output "postgres_fqdn" {
  description = "Private FQDN of the PostgreSQL flexible server."
  value       = azurerm_postgresql_flexible_server.main.fqdn
}

output "postgres_database_name" {
  description = "Application database name."
  value       = azurerm_postgresql_flexible_server_database.main.name
}

output "app_identity_client_id" {
  description = "Client ID of the workload identity used by the API."
  value       = azurerm_user_assigned_identity.app.client_id
}

output "app_identity_principal_id" {
  description = "Object ID of the workload identity used by the API."
  value       = azurerm_user_assigned_identity.app.principal_id
}

output "log_analytics_workspace_id" {
  description = "Log Analytics workspace receiving platform telemetry."
  value       = azurerm_log_analytics_workspace.main.id
}

output "application_insights_connection_string" {
  description = "Application Insights connection string for telemetry exporters."
  value       = azurerm_application_insights.main.connection_string
  sensitive   = true
}
