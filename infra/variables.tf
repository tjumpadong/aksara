variable "project_name" {
  description = "Short project name used as the resource name prefix."
  type        = string
  default     = "aksara"

  validation {
    condition     = can(regex("^[a-z][a-z0-9]{2,15}$", var.project_name))
    error_message = "project_name must be 3-16 lowercase alphanumeric characters starting with a letter."
  }
}

variable "environment" {
  description = "Deployment environment name."
  type        = string
  default     = "dev"

  validation {
    condition     = can(regex("^[a-z][a-z0-9]{1,9}$", var.environment))
    error_message = "environment must be 2-10 lowercase alphanumeric characters starting with a letter."
  }
}

variable "location" {
  description = "Azure region for all resources."
  type        = string
  default     = "southeastasia"
}

variable "tags" {
  description = "Additional tags applied to every resource."
  type        = map(string)
  default     = {}
}

variable "kubernetes_version" {
  description = "AKS control plane version. Null uses the regional default."
  type        = string
  default     = null
}

variable "node_count" {
  description = "Number of nodes in the system node pool."
  type        = number
  default     = 2
}

variable "node_vm_size" {
  description = "VM size for the AKS system node pool."
  type        = string
  default     = "Standard_D2s_v5"
}

variable "search_sku" {
  description = "Azure AI Search pricing tier."
  type        = string
  default     = "basic"
}

variable "openai_chat_deployment_name" {
  description = "Deployment name used by the API for chat completions."
  type        = string
  default     = "chat"
}

variable "openai_chat_model_name" {
  description = "Azure OpenAI chat model name. Confirm availability in the target region."
  type        = string
  default     = "gpt-4o"
}

variable "openai_chat_model_version" {
  description = "Azure OpenAI chat model version. Confirm availability in the target region."
  type        = string
  default     = "2024-11-20"
}

variable "openai_chat_capacity" {
  description = "Chat deployment capacity in thousands of tokens per minute."
  type        = number
  default     = 10
}

variable "openai_embedding_deployment_name" {
  description = "Deployment name used by the API for embeddings."
  type        = string
  default     = "embedding"
}

variable "openai_embedding_model_name" {
  description = "Azure OpenAI multilingual embedding model name."
  type        = string
  default     = "text-embedding-3-large"
}

variable "openai_embedding_model_version" {
  description = "Azure OpenAI embedding model version."
  type        = string
  default     = "1"
}

variable "openai_embedding_capacity" {
  description = "Embedding deployment capacity in thousands of tokens per minute."
  type        = number
  default     = 10
}

variable "postgres_version" {
  description = "PostgreSQL major version for the flexible server."
  type        = string
  default     = "16"
}

variable "postgres_sku_name" {
  description = "PostgreSQL flexible server SKU."
  type        = string
  default     = "B_Standard_B1ms"
}

variable "postgres_storage_mb" {
  description = "PostgreSQL storage size in MB."
  type        = number
  default     = 32768
}
