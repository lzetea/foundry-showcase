// Optional second-region deployment of scenario 08 (Woodgrove RFP & DDQ Assistant).
//
// Use it when the primary Foundry account is unavailable in its region (for example, data-plane
// calls failing while ARM reports the account healthy). It adds a second Foundry account and project
// and reuses everything else from the primary deployment: AI Search, Application Insights, APIM (MCP
// server, A2A proxy, /openai gateway) and the Container Apps.
//
//   az deployment group create -g <rg> -f infra/scenarios/rfp-copilot-fallback.bicep -p accountName=<name> ...
//
// Then run the scenario scripts with WOODGROVE_ENV_OVERLAY=.env.fallback and a WOODGROVE_KNOWLEDGE_SUFFIX
// (see "Second-region fallback" in agents/asset_management/08_rfp_copilot/README.md).

targetScope = 'resourceGroup'

@description('Region of the fallback Foundry account.')
param location string = 'eastus2'

@description('Name and custom subdomain of the fallback Foundry account. Avoid the aif- prefix: the primary scripts discover their account by that prefix.')
param accountName string

param projectName string = 'woodgrove-rfp-demo'
param searchServiceName string
param applicationInsightsName string

@secure()
param applicationInsightsConnectionString string

param apimServiceName string

@description('Object id of the presenter, who creates agents and runs the demo scripts.')
param userPrincipalId string

param miniModelCapacity int = 400
param embeddingCapacity int = 200

var tags = {
  workload: 'woodgrove-rfp-ddq-demo'
  dataClassification: 'synthetic-only'
  purpose: 'regional-fallback'
}

var roles = {
  azureAiUser: '53ca6127-db72-4b80-b1b0-d745d6d5456d'
  searchIndexDataReader: '1407120a-92aa-4202-b7e9-c0e197c71c8f'
  cognitiveServicesOpenAiUser: '5e0bd9bd-7b93-4f28-af87-19fc36ad61bd'
  reader: 'acdd72a7-3385-48ef-bd42-f606fba81ae7'
}

resource search 'Microsoft.Search/searchServices@2024-06-01-preview' existing = {
  name: searchServiceName
}

resource appInsights 'Microsoft.Insights/components@2020-02-02' existing = {
  name: applicationInsightsName
}

resource apim 'Microsoft.ApiManagement/service@2024-06-01-preview' existing = {
  name: apimServiceName
}

resource account 'Microsoft.CognitiveServices/accounts@2025-06-01' = {
  name: accountName
  location: location
  tags: tags
  kind: 'AIServices'
  sku: {
    name: 'S0'
  }
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    customSubDomainName: accountName
    allowProjectManagement: true
    disableLocalAuth: true
    publicNetworkAccess: 'Enabled'
  }
}

resource miniModel 'Microsoft.CognitiveServices/accounts/deployments@2025-06-01' = {
  parent: account
  name: 'gpt-5.4-mini'
  sku: {
    name: 'GlobalStandard'
    capacity: miniModelCapacity
  }
  properties: {
    model: {
      format: 'OpenAI'
      name: 'gpt-5.4-mini'
      version: '2026-03-17'
    }
    versionUpgradeOption: 'NoAutoUpgrade'
  }
}

// The account accepts one write at a time: serialize the deployments and the project.
resource embeddingModel 'Microsoft.CognitiveServices/accounts/deployments@2025-06-01' = {
  parent: account
  name: 'text-embedding-3-small'
  sku: {
    name: 'GlobalStandard'
    capacity: embeddingCapacity
  }
  properties: {
    model: {
      format: 'OpenAI'
      name: 'text-embedding-3-small'
      version: '1'
    }
  }
  dependsOn: [ miniModel ]
}

resource project 'Microsoft.CognitiveServices/accounts/projects@2025-06-01' = {
  parent: account
  name: projectName
  location: location
  tags: tags
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    displayName: 'Woodgrove RFP & DDQ Assistant (demo, fallback region)'
    description: 'Synthetic Woodgrove Asset Management RFP/DDQ multi-agent demo: Foundry IQ, MCP via APIM, A2A.'
  }
  dependsOn: [ embeddingModel ]
}

resource appiConnection 'Microsoft.CognitiveServices/accounts/projects/connections@2025-04-01-preview' = {
  parent: project
  name: 'woodgrove-appi-connection'
  properties: {
    category: 'AppInsights'
    target: appInsights.id
    authType: 'ApiKey'
    isSharedToAll: true
    credentials: {
      key: applicationInsightsConnectionString
    }
    metadata: {
      ApiType: 'Azure'
      ResourceId: appInsights.id
    }
  }
}

resource searchConnection 'Microsoft.CognitiveServices/accounts/projects/connections@2025-04-01-preview' = {
  parent: project
  name: 'woodgrove-search-connection'
  properties: {
    category: 'CognitiveSearch'
    target: 'https://${searchServiceName}.search.windows.net'
    authType: 'AAD'
    isSharedToAll: true
    metadata: {
      ApiType: 'Azure'
      ResourceId: search.id
    }
  }
  dependsOn: [ appiConnection ]
}

// ------------------------------------------------------------
// RBAC: same model as the primary deployment, plus the presenter and APIM on the new account
// ------------------------------------------------------------
resource projectSearchReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: search
  name: guid(search.id, project.id, roles.searchIndexDataReader)
  properties: {
    principalId: project.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.searchIndexDataReader)
  }
}

resource projectAiUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: account
  name: guid(account.id, project.id, roles.azureAiUser)
  properties: {
    principalId: project.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.azureAiUser)
  }
}

resource projectAppInsightsReader 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: appInsights
  name: guid(appInsights.id, project.id, roles.reader)
  properties: {
    principalId: project.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.reader)
  }
}

// Knowledge sources embed documents and queries with the search identity.
resource searchOpenAiUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: account
  name: guid(account.id, search.id, roles.cognitiveServicesOpenAiUser)
  properties: {
    principalId: search.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.cognitiveServicesOpenAiUser)
  }
}

resource userAiUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: account
  name: guid(account.id, userPrincipalId, roles.azureAiUser)
  properties: {
    principalId: userPrincipalId
    principalType: 'User'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.azureAiUser)
  }
}

// The APIM /openai gateway (used by the LangChain analytics agent) authenticates with its managed identity.
resource apimOpenAiUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: account
  name: guid(account.id, apim.id, roles.cognitiveServicesOpenAiUser)
  properties: {
    principalId: apim.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.cognitiveServicesOpenAiUser)
  }
}

output accountEndpoint string = account.properties.endpoint
output projectEndpoint string = 'https://${accountName}.services.ai.azure.com/api/projects/${projectName}'
output openAiBackendUrl string = 'https://${accountName}.openai.azure.com/openai'
