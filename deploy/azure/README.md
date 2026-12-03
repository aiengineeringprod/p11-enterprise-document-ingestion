# Azure deployment (not executed)

`main.bicep` deploys the API and UI images to an **existing** Container Apps
environment and grants the API's user-assigned identity AcrPull and
Cognitive Services OpenAI User. It is a template only. No subscription was
touched, and no Bicep compilation was performed in this workspace because the
Azure CLI and Bicep tooling are not installed here.

## Prerequisites (operator-owned)

- A resource group, a VNet-integrated Container Apps environment with private
  connectivity to PostgreSQL, and an Azure Container Registry.
- Azure Database for PostgreSQL Flexible Server 16 with a dedicated application
  database and `vector` allowed and enabled: `CREATE EXTENSION IF NOT EXISTS vector;`.
- An Azure OpenAI account with an **embedding** deployment (for example
  `text-embedding-3-small`). The API requests 384 dimensions to match the
  `vector(384)` column. Use a different dimension only after a schema migration.
- Rights to create role assignments. Database credentials stay in Container Apps
  secrets; inference uses managed identity.

## Build and validate

Run from the project directory with `RG`, `ACR` and an immutable `TAG` set:

```sh
az login
az acr build --registry "$ACR" --image "p11-api:$TAG" --file backend/Dockerfile backend
az acr build --registry "$ACR" --image "p11-ui:$TAG" --file frontend/Dockerfile frontend
az bicep build --file deploy/azure/main.bicep
```

Keep the parameter file outside source control. It supplies `managedEnvironmentId`,
`registryName`, `apiImage`, `uiImage`, `databaseUrl` (`postgresql+asyncpg://...?ssl=require`),
`authKeys` (a JSON object mapping a random 32+ character key to
`{"tenant_id": "...", "caller_id": "...", "role": "steward"}`), `openAiAccountName`
and `openAiDeployment`.

Set `MODEL_PROVIDER=azure` (the template does this) and the `AZURE_OPENAI_*` values.
The API then calls the embeddings endpoint with `DefaultAzureCredential`. Retries
are bounded and transient only. Live Azure behaviour has not been verified.
