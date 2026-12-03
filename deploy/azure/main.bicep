targetScope = 'resourceGroup'

param location string = resourceGroup().location
param prefix string = 'p11-ingest'
@description('Existing VNet-integrated Container Apps environment with database connectivity')
param managedEnvironmentId string
@description('Existing registry in this resource group')
param registryName string
param apiImage string
param uiImage string
@secure()
@description('postgresql+asyncpg URL with ssl=require and URL-encoded credentials')
param databaseUrl string
@secure()
@description('JSON mapping random API keys to tenant_id, caller_id and role')
param authKeys string
param openAiAccountName string
// Embedding deployment, e.g. text-embedding-3-small. Requested at 384 dimensions by the API.
param openAiDeployment string

resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: '${prefix}-identity'
  location: location
}
resource registry 'Microsoft.ContainerRegistry/registries@2023-07-01' existing = {
  name: registryName
}
resource openAi 'Microsoft.CognitiveServices/accounts@2023-05-01' existing = {
  name: openAiAccountName
}
resource modelAccess 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(openAi.id, identity.id, 'openai-user')
  scope: openAi
  properties: {
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId(
      'Microsoft.Authorization/roleDefinitions',
      '5e0bd9bd-7b93-4f28-af87-19fc36ad61bd'
    )
  }
}
resource imageAccess 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(registry.id, identity.id, 'acr-pull')
  scope: registry
  properties: {
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId(
      'Microsoft.Authorization/roleDefinitions',
      '7f951dda-4ed3-4680-a7ca-43fe172d538d'
    )
  }
}
resource api 'Microsoft.App/containerApps@2024-03-01' = {
  name: '${prefix}-api'
  location: location
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${identity.id}': {} }
  }
  properties: {
    managedEnvironmentId: managedEnvironmentId
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: { external: false, targetPort: 8000, transport: 'http', allowInsecure: false }
      registries: [{ server: registry.properties.loginServer, identity: identity.id }]
      secrets: [{ name: 'database-url', value: databaseUrl }, { name: 'auth-keys', value: authKeys }]
    }
    template: {
      scale: { minReplicas: 1, maxReplicas: 1 }
      containers: [
        {
          name: 'api'
          image: apiImage
          resources: { cpu: json('0.5'), memory: '1Gi' }
          env: [
            { name: 'DATABASE_URL', secretRef: 'database-url' }
            { name: 'AUTH_KEYS', secretRef: 'auth-keys' }
            { name: 'MODEL_PROVIDER', value: 'azure' }
            { name: 'AZURE_CLIENT_ID', value: identity.properties.clientId }
            { name: 'AZURE_OPENAI_ENDPOINT', value: openAi.properties.endpoint }
            { name: 'AZURE_OPENAI_EMBEDDING_DEPLOYMENT', value: openAiDeployment }
            { name: 'AZURE_OPENAI_API_VERSION', value: '2024-10-21' }
          ]
          probes: [
            { type: 'Liveness', httpGet: { path: '/health/live', port: 8000 }, initialDelaySeconds: 10 }
            { type: 'Readiness', httpGet: { path: '/health/ready', port: 8000 }, initialDelaySeconds: 5 }
          ]
        }
      ]
    }
  }
  dependsOn: [imageAccess, modelAccess]
}
resource ui 'Microsoft.App/containerApps@2024-03-01' = {
  name: '${prefix}-ui'
  location: location
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${identity.id}': {} }
  }
  properties: {
    managedEnvironmentId: managedEnvironmentId
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: { external: true, targetPort: 8080, transport: 'http', allowInsecure: false }
      registries: [{ server: registry.properties.loginServer, identity: identity.id }]
    }
    template: {
      scale: { minReplicas: 1, maxReplicas: 1 }
      containers: [
        {
          name: 'ui'
          image: uiImage
          resources: { cpu: json('0.25'), memory: '0.5Gi' }
          env: [{ name: 'BACKEND_UPSTREAM', value: 'https://${api.properties.configuration.ingress.fqdn}' }]
        }
      ]
    }
  }
  dependsOn: [imageAccess]
}
output uiUrl string = 'https://${ui.properties.configuration.ingress.fqdn}'
