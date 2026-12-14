# Infrastructure Baseline

This directory contains the OpenTofu baseline for the Azure-centered Aksara platform. It provisions the managed services selected in [ADR-0011](../docs/decisions/adr-0011-azure-technology-stack.md) and the identity and network foundation the application needs.

**Status:** `In Progress`. The configuration is formatted and passes `tofu validate` against azurerm 4.81.0. It has not been applied to a subscription, so no environment exists yet.

## What It Creates

| Resource | Purpose |
|---|---|
| Resource group | Container for the environment |
| Virtual network and subnets | AKS nodes and private endpoints |
| Azure Container Registry (Basic) | Application images |
| AKS cluster (OIDC issuer and workload identity enabled) | Container orchestration |
| Log Analytics workspace and Application Insights | Infrastructure monitoring and telemetry |
| Key Vault (RBAC authorization, purge protection) | Application secrets |
| Storage account and `documents` container | Source documents and derived artifacts |
| Service Bus namespace and `ingestion` queue | Asynchronous ingestion |
| Azure AI Search (Basic, semantic ranker) | Hybrid lexical and vector retrieval |
| Azure OpenAI account with `chat` and `embedding` deployments | Generation and multilingual embeddings |
| Azure Document Intelligence account | Layout-aware document extraction |
| PostgreSQL Flexible Server, `aksara` database, private endpoint | Metadata, versions, and ACLs |
| User-assigned identities and federated credential | Workload identity for the API |
| Role assignments | Least-privilege access for the API identity |

The OpenAI deployment names match the application defaults (`chat`, `embedding`). Model names and versions are variables because regional availability changes; confirm them before the first apply.

## Prerequisites

- An Azure subscription and permission to create resources and role assignments (Owner or User Access Administrator plus Contributor).
- Azure CLI authenticated with `az login` and the correct subscription selected.
- OpenTofu 1.10 or later.
- The `Microsoft.CognitiveServices`, `Microsoft.Search`, `Microsoft.ServiceBus`, `Microsoft.DBforPostgreSQL`, `Microsoft.ContainerService`, and `Microsoft.Storage` resource providers registered.

## State

State is local by default so the baseline is easy to inspect. Local state is not acceptable for shared or production use.

Before the first shared deployment, configure an Azure Storage backend with state locking and encryption, and restrict access to the state container. State can contain resource identifiers and sensitive output values. Never commit `*.tfstate`, plan files, or `terraform.tfvars`.

```hcl
terraform {
  backend "azurerm" {
    resource_group_name  = "aksara-tfstate"
    storage_account_name = "aksaratfstate"
    container_name       = "tfstate"
    key                  = "aksara-dev.tfstate"
  }
}
```

## Usage

```bash
cd infra
cp terraform.tfvars.example terraform.tfvars
# edit terraform.tfvars
tofu init
tofu fmt -recursive
tofu validate
tofu plan -out=tfplan
tofu apply tfplan
tofu output
```

`tofu apply` creates billable resources. Review the plan and the cost implications before applying. Tear down non-production environments with `tofu destroy`; Key Vault purge protection and soft delete will delay recreation of the same vault name.

## Identity Model

The API runs under the user-assigned identity `aksara-<env>-api`. Its federated credential trusts the AKS OIDC issuer for the service account:

```
system:serviceaccount:aksara:aksara-api
```

The API identity receives only these roles:

- Key Vault Secrets User
- Storage Blob Data Contributor
- Azure Service Bus Data Sender and Receiver
- Search Index Data Contributor, Search Index Data Reader, and Search Service Contributor
- Cognitive Services OpenAI User
- Cognitive Services User on Document Intelligence
- Monitoring Metrics Publisher on Application Insights

PostgreSQL uses Microsoft Entra authentication only: password authentication is disabled, and the API identity is the server's Entra administrator. The application obtains a token for `https://ossrdbms-aad.database.windows.net/.default` and connects as `aksara-api`. No database password is stored in configuration or state.

The AKS cluster has its own user-assigned identity with Network Contributor on the virtual network. The kubelet identity receives AcrPull on the registry.

## Network

- Virtual network: `10.20.0.0/16`
- AKS subnet: `10.20.0.0/22` (Azure CNI)
- Data subnet: `10.20.4.0/24` (private endpoints)
- PostgreSQL private endpoint with a linked `privatelink.postgres.database.azure.com` zone

Storage, Key Vault, Service Bus, Azure AI Search, Azure OpenAI, and Document Intelligence currently use public endpoints with local (key) authentication disabled, so callers must use Microsoft Entra identities. Add private endpoints and DNS zones for these services before production. This is the largest known gap between the baseline and the security architecture.

## Application Configuration

Map the outputs to the API environment:

| Output | Environment variable |
|---|---|
| `openai_endpoint` | `AZURE_OPENAI_ENDPOINT` |
| `search_endpoint` | `AZURE_SEARCH_ENDPOINT` |
| `storage_account_url` | `AZURE_STORAGE_ACCOUNT_URL` |
| `service_bus_namespace` | `AZURE_SERVICE_BUS_NAMESPACE` |
| `document_intelligence_endpoint` | `AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT` |
| `key_vault_uri` | `AZURE_KEY_VAULT_URL` |
| `app_identity_client_id` | `AZURE_CLIENT_ID` |
| `postgres_fqdn` | Host in `DATABASE_URL` |
| `application_insights_connection_string` | Telemetry exporter configuration |

The API uses `DefaultAzureCredential`, so the same configuration works with `az login` locally and workload identity in AKS.

## Known Limitations

- No private endpoints for services other than PostgreSQL.
- No Azure Firewall, egress restrictions, or network segmentation beyond the two subnets.
- No Kubernetes manifests, ingress controller, DNS, or TLS certificates.
- No Entra app registration for end-user authentication; the API validates tokens once that registration exists.
- No budget alerts or cost controls.
- No remote state backend is configured by default.
- No backup or disaster-recovery configuration beyond platform defaults.
- Model names and versions must be confirmed for the target region.

## Validation

The CI infrastructure job runs:

```bash
tofu fmt -check -recursive infra
tofu -chdir=infra init -backend=false -input=false
tofu -chdir=infra validate
```

`tofu validate` checks configuration and provider schema. It does not verify quota, model availability, policy assignments, or runtime behavior. A first apply in a sandbox subscription remains the required proof.
