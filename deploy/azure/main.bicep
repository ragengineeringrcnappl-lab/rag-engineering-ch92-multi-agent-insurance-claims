// Azure deployment sketch for Chapter 92 (Container Apps, PostgreSQL Flexible Server, Azure OpenAI).
// NOT VALIDATED: no Azure CLI was available when this was written. Run `az bicep build --file main.bicep`
// and `az deployment group what-if` before use. Secrets must come from Key Vault references, not parameters.
@description('Azure region for all resources.')
param location string = resourceGroup().location

@description('Short name prefix, lower case.')
param prefix string = 'mac92'

@description('Container image for the backend services (built from backend/Dockerfile).')
param backendImage string

@description('Container image for the nginx UI (built from frontend/Dockerfile).')
param frontendImage string

@description('PostgreSQL administrator login. The password is generated and stored in Key Vault.')
param dbAdminLogin string = 'claimsadmin'

@secure()
@description('PostgreSQL administrator password. Pass from Key Vault in the pipeline.')
param dbAdminPassword string

@description('Feature flags as environment variables. Read by app/feature_flags.py.')
param ffAzureEmbeddingsEnabled bool = true
param ffAzureChatEnabled bool = true
param ffInjectionQuarantineEnabled bool = true

@description('Embedding deployment name. Dimensions are requested at 1536 to fit the pgvector HNSW limit.')
param embeddingDeployment string = 'text-embedding-3-large'
param chatDeployment string = 'gpt-4o-mini'

var suffix = uniqueString(resourceGroup().id)

resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: '${prefix}-logs-${suffix}'
  location: location
  properties: { retentionInDays: 30, sku: { name: 'PerGB2018' } }
}

resource envApp 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: '${prefix}-env-${suffix}'
  location: location
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: { customerId: logs.properties.customerId, sharedKey: logs.listKeys().primarySharedKey }
    }
  }
}

resource pg 'Microsoft.DBforPostgreSQL/flexibleServers@2023-12-01-preview' = {
  name: '${prefix}-pg-${suffix}'
  location: location
  sku: { name: 'Standard_D2ds_v5', tier: 'GeneralPurpose' }
  properties: {
    version: '17'
    administratorLogin: dbAdminLogin
    administratorLoginPassword: dbAdminPassword
    storage: { storageSizeGB: 64 }
    backup: { backupRetentionDays: 14, geoRedundantBackup: 'Disabled' }
    network: { publicNetworkAccess: 'Enabled' }
  }
}

// pgvector must be allow-listed before CREATE EXTENSION vector runs in app/db/schema.sql.
resource pgAllowVector 'Microsoft.DBforPostgreSQL/flexibleServers/configurations@2023-12-01-preview' = {
  parent: pg
  name: 'azure.extensions'
  properties: { value: 'VECTOR', source: 'user-override' }
}

resource openai 'Microsoft.CognitiveServices/accounts@2024-04-01-preview' = {
  name: '${prefix}-aoai-${suffix}'
  location: location
  kind: 'OpenAI'
  sku: { name: 'S0' }
  properties: { customSubDomainName: '${prefix}-aoai-${suffix}', publicNetworkAccess: 'Enabled' }
}

resource embedDeploy 'Microsoft.CognitiveServices/accounts/deployments@2024-04-01-preview' = {
  parent: openai
  name: embeddingDeployment
  sku: { name: 'Standard', capacity: 30 }
  properties: { model: { format: 'OpenAI', name: 'text-embedding-3-large', version: '1' } }
}

resource chatDeploy 'Microsoft.CognitiveServices/accounts/deployments@2024-04-01-preview' = {
  parent: openai
  name: chatDeployment
  sku: { name: 'Standard', capacity: 30 }
  properties: { model: { format: 'OpenAI', name: 'gpt-4o-mini', version: '2024-07-18' } }
  dependsOn: [ embedDeploy ]
}

var sharedEnv = [
  { name: 'ENVIRONMENT', value: 'production' }
  { name: 'DEMO_IDENTITY_ENABLED', value: 'false' }
  { name: 'ALLOW_FAULT_INJECTION', value: 'false' }
  { name: 'EMBEDDING_MODEL_ID', value: 'text-embedding-3-large' }
  { name: 'EMBEDDING_DIMENSIONS', value: '1536' }
  { name: 'FF_AZURE_EMBEDDINGS_ENABLED', value: string(ffAzureEmbeddingsEnabled) }
  { name: 'FF_AZURE_CHAT_ENABLED', value: string(ffAzureChatEnabled) }
  { name: 'FF_INJECTION_QUARANTINE_ENABLED', value: string(ffInjectionQuarantineEnabled) }
  { name: 'AZURE_OPENAI_ENDPOINT', value: openai.properties.endpoint }
  { name: 'AZURE_EMBEDDING_DEPLOYMENT', value: embeddingDeployment }
  { name: 'AZURE_CHAT_DEPLOYMENT', value: chatDeployment }
  // Set DATABASE_URL, IDENTITY_SECRET, DECISION_SIGNING_KEY and AZURE_OPENAI_API_KEY as Key Vault secret references.
]

resource controlApp 'Microsoft.App/containerApps@2024-03-01' = {
  name: '${prefix}-control'
  location: location
  properties: {
    managedEnvironmentId: envApp.id
    configuration: { ingress: { external: false, targetPort: 8001 } }
    template: {
      containers: [
        { name: 'control', image: backendImage, command: [ 'uvicorn', 'app.control_plane.api:app', '--host', '0.0.0.0', '--port', '8001' ], env: sharedEnv }
      ]
      scale: { minReplicas: 1, maxReplicas: 3 }
    }
  }
}

resource dataApp 'Microsoft.App/containerApps@2024-03-01' = {
  name: '${prefix}-data'
  location: location
  properties: {
    managedEnvironmentId: envApp.id
    configuration: { ingress: { external: false, targetPort: 8000 } }
    template: {
      containers: [
        { name: 'data', image: backendImage, command: [ 'uvicorn', 'app.data_plane.api:app', '--host', '0.0.0.0', '--port', '8000' ], env: sharedEnv }
      ]
      scale: { minReplicas: 1, maxReplicas: 5 }
    }
  }
}

resource uiApp 'Microsoft.App/containerApps@2024-03-01' = {
  name: '${prefix}-ui'
  location: location
  properties: {
    managedEnvironmentId: envApp.id
    configuration: { ingress: { external: true, targetPort: 80 } }
    template: {
      containers: [ { name: 'ui', image: frontendImage } ]
      scale: { minReplicas: 1, maxReplicas: 2 }
    }
  }
}

output uiUrl string = 'https://${uiApp.properties.configuration.ingress.fqdn}'
