// ============================================================
// Scenario 08 — Woodgrove RFP & DDQ Copilot (standalone, incremental)
//
// Adds, next to the existing sandbox foundation (never redeploys it):
//   * a dedicated Foundry project + App Insights / AI Search connections + RBAC
//   * an optional gpt-5.4-mini deployment on the existing Foundry account
//   * two Container Apps: the synthetic fund-data REST API and the external
//     LangChain portfolio-analytics agent (A2A)
//   * APIM: the fund-data REST API imported from OpenAPI, exposed as an MCP
//     server (REST -> MCP, no MCP code in the backend) behind one product
//
// Deployed by agents/asset_management/08_rfp_copilot/deploy.py. All data is synthetic.
// ============================================================

targetScope = 'resourceGroup'

param location string = resourceGroup().location

@description('Existing Foundry (AI Services) account.')
param accountName string

@description('New Foundry project for the Woodgrove demo.')
param projectName string = 'woodgrove-rfp-demo'

@description('Existing Azure AI Search service (Foundry IQ).')
param searchServiceName string

@description('Existing Application Insights component shared by the sandbox.')
param applicationInsightsName string

@secure()
@description('Connection string of the Application Insights component.')
param applicationInsightsConnectionString string

@description('Existing Container Apps environment.')
param managedEnvironmentName string

@description('Existing ACR login server, for example registry.azurecr.io.')
param registryServer string

@description('Existing user-assigned identity with AcrPull.')
param userAssignedIdentityName string

@secure()
@description('APIM /openai subscription key for the LangChain agent (read by deploy.py via ARM listSecrets; the sandbox Key Vault is private).')
param apimOpenAiKey string

@description('Existing API Management service (also the Foundry AI gateway).')
param apimServiceName string

@description('Fund API image. Empty skips both Container Apps (project-only deployment).')
param fundApiImage string = ''

@description('Portfolio-analytics agent image. Empty skips the analytics app.')
param analyticsImage string = ''

@secure()
@minLength(32)
@description('Shared secret APIM injects into backend calls; the fund API rejects anything else.')
param backendKey string

@secure()
@minLength(32)
@description('API key callers (Foundry A2A connection) must present to the analytics agent.')
param analyticsApiKey string

@description('Model deployment the LangChain agent uses through the APIM /openai gateway.')
param analyticsModelDeployment string = 'gpt-5.4-mini'

@description('URL the analytics agent card advertises. Set to the Control Plane (AI gateway) proxy URL so A2A clients never bypass the gateway; empty uses the Container Apps URL.')
param analyticsPublicUrl string = ''

@description('Create the gpt-5.4-mini deployment on the Foundry account.')
param deployMiniModel bool = true

@description('gpt-5.4-mini GlobalStandard capacity (thousands of tokens per minute).')
param miniModelCapacity int = 500

var tags = {
  workload: 'woodgrove-rfp-ddq-demo'
  dataClassification: 'synthetic-only'
}

var roles = {
  azureAiUser: '53ca6127-db72-4b80-b1b0-d745d6d5456d'
  searchIndexDataReader: '1407120a-92aa-4202-b7e9-c0e197c71c8f'
  cognitiveServicesOpenAiUser: '5e0bd9bd-7b93-4f28-af87-19fc36ad61bd'
  reader: 'acdd72a7-3385-48ef-bd42-f606fba81ae7'
}

// ------------------------------------------------------------
// Existing foundation
// ------------------------------------------------------------
resource account 'Microsoft.CognitiveServices/accounts@2025-06-01' existing = {
  name: accountName
}

resource search 'Microsoft.Search/searchServices@2024-06-01-preview' existing = {
  name: searchServiceName
}

resource appInsights 'Microsoft.Insights/components@2020-02-02' existing = {
  name: applicationInsightsName
}

resource environment 'Microsoft.App/managedEnvironments@2025-01-01' existing = {
  name: managedEnvironmentName
}

resource appsIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' existing = {
  name: userAssignedIdentityName
}

resource apim 'Microsoft.ApiManagement/service@2024-06-01-preview' existing = {
  name: apimServiceName
}

resource apimLogger 'Microsoft.ApiManagement/service/loggers@2024-06-01-preview' existing = {
  parent: apim
  name: 'appinsights-logger'
}

// ------------------------------------------------------------
// Model + project
// ------------------------------------------------------------
resource miniModel 'Microsoft.CognitiveServices/accounts/deployments@2025-06-01' = if (deployMiniModel) {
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

resource project 'Microsoft.CognitiveServices/accounts/projects@2025-06-01' = {
  parent: account
  name: projectName
  location: location
  tags: tags
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    displayName: 'Woodgrove RFP & DDQ Copilot (demo)'
    description: 'Synthetic Woodgrove Asset Management RFP/DDQ multi-agent demo: Foundry IQ, MCP via APIM, A2A.'
  }
  // The account accepts one write at a time: serialize after the model deployment.
  dependsOn: [ miniModel ]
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
}

// ------------------------------------------------------------
// RBAC — least privilege for the project and the search service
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

// Knowledge bases call the embedding / planning models with the search identity.
resource searchOpenAiUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: account
  name: guid(account.id, search.id, roles.cognitiveServicesOpenAiUser)
  properties: {
    principalId: search.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.cognitiveServicesOpenAiUser)
  }
}

// ------------------------------------------------------------
// Container Apps
// ------------------------------------------------------------
var fundApiName = 'ca-woodgrove-fund-api'
var analyticsName = 'ca-woodgrove-analytics'
var fundApiUrl = 'https://${fundApiName}.${environment.properties.defaultDomain}'
var analyticsUrl = 'https://${analyticsName}.${environment.properties.defaultDomain}/'

resource fundApi 'Microsoft.App/containerApps@2025-01-01' = if (!empty(fundApiImage)) {
  name: fundApiName
  location: location
  tags: tags
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${appsIdentity.id}': {}
    }
  }
  properties: {
    managedEnvironmentId: environment.id
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        external: true
        targetPort: 8080
        transport: 'http'
        allowInsecure: false
      }
      registries: [
        {
          server: registryServer
          identity: appsIdentity.id
        }
      ]
      secrets: [
        {
          name: 'backend-key'
          value: backendKey
        }
        {
          name: 'application-insights'
          value: applicationInsightsConnectionString
        }
      ]
    }
    template: {
      // One warm replica: the SQLite draft store is replica-local by design.
      scale: {
        minReplicas: 1
        maxReplicas: 1
      }
      containers: [
        {
          name: 'fund-api'
          image: fundApiImage
          resources: {
            cpu: json('0.5')
            memory: '1Gi'
          }
          env: [
            {
              name: 'WOODGROVE_BACKEND_KEY'
              secretRef: 'backend-key'
            }
            {
              name: 'APPLICATIONINSIGHTS_CONNECTION_STRING'
              secretRef: 'application-insights'
            }
            {
              name: 'OTEL_SERVICE_NAME'
              value: 'woodgrove-fund-data-api'
            }
          ]
          probes: [
            {
              type: 'Readiness'
              httpGet: {
                path: '/healthz'
                port: 8080
              }
              initialDelaySeconds: 5
              periodSeconds: 10
            }
            {
              type: 'Liveness'
              httpGet: {
                path: '/healthz'
                port: 8080
              }
              initialDelaySeconds: 15
              periodSeconds: 30
            }
          ]
        }
      ]
    }
  }
}

resource analytics 'Microsoft.App/containerApps@2025-01-01' = if (!empty(analyticsImage)) {
  name: analyticsName
  location: location
  tags: tags
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${appsIdentity.id}': {}
    }
  }
  properties: {
    managedEnvironmentId: environment.id
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        external: true
        targetPort: 8090
        transport: 'http'
        allowInsecure: false
      }
      registries: [
        {
          server: registryServer
          identity: appsIdentity.id
        }
      ]
      secrets: [
        {
          name: 'analytics-api-key'
          value: analyticsApiKey
        }
        {
          name: 'apim-openai-key'
          value: apimOpenAiKey
        }
        {
          name: 'application-insights'
          value: applicationInsightsConnectionString
        }
      ]
    }
    template: {
      scale: {
        minReplicas: 1
        maxReplicas: 2
      }
      containers: [
        {
          name: 'portfolio-analytics'
          image: analyticsImage
          resources: {
            cpu: json('0.5')
            memory: '1Gi'
          }
          env: [
            {
              name: 'WOODGROVE_ANALYTICS_API_KEY'
              secretRef: 'analytics-api-key'
            }
            {
              name: 'WOODGROVE_ANALYTICS_PUBLIC_URL'
              value: empty(analyticsPublicUrl) ? analyticsUrl : analyticsPublicUrl
            }
            {
              name: 'WOODGROVE_ANALYTICS_AGENT_ID'
              value: 'woodgrove-analytics'
            }
            {
              // External agent, governed model access: its LLM calls go through the APIM /openai gateway.
              name: 'AZURE_OPENAI_ENDPOINT'
              value: '${apim.properties.gatewayUrl}/openai'
            }
            {
              name: 'AZURE_OPENAI_API_KEY'
              secretRef: 'apim-openai-key'
            }
            {
              name: 'MODEL_DEPLOYMENT_NAME'
              value: analyticsModelDeployment
            }
            {
              name: 'APPLICATIONINSIGHTS_CONNECTION_STRING'
              secretRef: 'application-insights'
            }
          ]
          probes: [
            {
              type: 'Readiness'
              httpGet: {
                path: '/healthz'
                port: 8090
              }
              initialDelaySeconds: 5
              periodSeconds: 10
            }
          ]
        }
      ]
    }
  }
}

// ------------------------------------------------------------
// APIM — existing REST API exposed as a governed MCP server
// ------------------------------------------------------------
resource backendKeyNamedValue 'Microsoft.ApiManagement/service/namedValues@2024-06-01-preview' = {
  parent: apim
  name: 'woodgrove-backend-key'
  properties: {
    displayName: 'woodgrove-backend-key'
    secret: true
    value: backendKey
  }
}

resource fundDataApi 'Microsoft.ApiManagement/service/apis@2024-06-01-preview' = {
  parent: apim
  name: 'woodgrove-fund-data'
  properties: {
    displayName: 'Woodgrove Fund Data & RFP Workspace (REST)'
    description: 'Synthetic system of record. Reached only through the Woodgrove MCP server and the woodgrove-demo-agents product.'
    path: 'woodgrove-fund-data'
    protocols: [ 'https' ]
    serviceUrl: fundApiUrl
    subscriptionRequired: true
    format: 'openapi+json'
    value: loadTextContent('rfp-copilot/fund-api.openapi.json')
  }
}

resource fundDataPolicy 'Microsoft.ApiManagement/service/apis/policies@2024-06-01-preview' = {
  parent: fundDataApi
  name: 'policy'
  properties: {
    format: 'rawxml'
    value: '''<policies>
  <inbound>
    <base />
    <set-header name="x-woodgrove-backend-key" exists-action="override">
      <value>{{woodgrove-backend-key}}</value>
    </set-header>
  </inbound>
  <backend>
    <base />
  </backend>
  <outbound>
    <base />
  </outbound>
  <on-error>
    <base />
  </on-error>
</policies>'''
  }
  dependsOn: [ backendKeyNamedValue ]
}

var mcpTools = [
  { name: 'get_firm_overview', description: 'Firm-level facts (AUM, headcount, ownership, affiliates).' }
  { name: 'list_funds', description: 'List funds with id, name, affiliate, benchmark, inception and AUM.' }
  { name: 'get_fund_profile', description: 'Strategy, objective, benchmark, vehicles, AUM and portfolio guidelines for one fund.' }
  { name: 'get_fund_performance', description: 'Trailing 1/3/5/10-year and since-inception returns, gross and net of fees, versus benchmark.' }
  { name: 'get_calendar_year_returns', description: 'Calendar-year gross, net and benchmark returns.' }
  { name: 'get_fund_fees', description: 'Share-class fees and separate-account schedule; pass mandate_usd_mm for an effective fee.' }
  { name: 'get_holdings_summary', description: 'Top ten holdings and sector/region weights.' }
  { name: 'get_investment_team', description: 'Portfolio managers, analyst headcount and personnel changes in the last three years.' }
  { name: 'save_rfp_draft', description: 'WRITE: save drafted DDQ answers to the RFP workspace. Requires human approval. Nothing is sent to the consultant.' }
  { name: 'get_rfp_draft', description: 'Read a saved RFP/DDQ draft by id.' }
]

resource mcpServer 'Microsoft.ApiManagement/service/apis@2025-09-01-preview' = {
  parent: apim
  name: 'woodgrove-fund-data-mcp'
  properties: {
    type: 'mcp'
    displayName: 'Woodgrove Fund Data MCP server'
    description: 'MCP server generated by API Management from the Woodgrove fund data REST API.'
    path: 'woodgrove-fund-data-mcp'
    protocols: [ 'https' ]
    subscriptionRequired: true
  }
}

resource mcpServerTools 'Microsoft.ApiManagement/service/apis/tools@2025-09-01-preview' = [for tool in mcpTools: {
  parent: mcpServer
  name: tool.name
  properties: {
    displayName: tool.name
    description: tool.description
    operationId: resourceId('Microsoft.ApiManagement/service/apis/operations', apimServiceName, fundDataApi.name, tool.name)
  }
}]

resource mcpServerPolicy 'Microsoft.ApiManagement/service/apis/policies@2025-09-01-preview' = {
  parent: mcpServer
  name: 'policy'
  properties: {
    format: 'rawxml'
    value: '''<policies>
  <inbound>
    <base />
    <rate-limit-by-key calls="120" renewal-period="60" counter-key="@(context.Subscription.Id)" />
  </inbound>
  <backend>
    <forward-request />
  </backend>
  <outbound>
    <base />
  </outbound>
  <on-error>
    <base />
  </on-error>
</policies>'''
  }
}

resource fundDataDiagnostics 'Microsoft.ApiManagement/service/apis/diagnostics@2024-06-01-preview' = {
  parent: fundDataApi
  name: 'applicationinsights'
  properties: {
    alwaysLog: 'allErrors'
    loggerId: apimLogger.id
    sampling: {
      samplingType: 'fixed'
      percentage: 100
    }
    logClientIp: false
  }
}

resource agentsProduct 'Microsoft.ApiManagement/service/products@2024-06-01-preview' = {
  parent: apim
  name: 'woodgrove-demo-agents'
  properties: {
    displayName: 'Woodgrove demo agents'
    description: 'Tools and systems of record approved for Woodgrove demo agents (synthetic data).'
    subscriptionRequired: true
    approvalRequired: false
    state: 'published'
  }
}

resource productFundData 'Microsoft.ApiManagement/service/products/apiLinks@2024-06-01-preview' = {
  parent: agentsProduct
  name: 'woodgrove-fund-data'
  properties: {
    apiId: fundDataApi.id
  }
}

resource productMcp 'Microsoft.ApiManagement/service/products/apiLinks@2024-06-01-preview' = {
  parent: agentsProduct
  name: 'woodgrove-fund-data-mcp'
  properties: {
    apiId: mcpServer.id
  }
}

resource agentsSubscription 'Microsoft.ApiManagement/service/subscriptions@2024-06-01-preview' = {
  parent: apim
  name: 'woodgrove-demo-foundry'
  properties: {
    displayName: 'Woodgrove demo - Foundry agents'
    scope: agentsProduct.id
    state: 'active'
  }
}

output projectName string = project.name
output projectEndpoint string = 'https://${accountName}.services.ai.azure.com/api/projects/${projectName}'
output projectResourceId string = project.id
output projectPrincipalId string = project.identity.principalId
output fundApiUrl string = fundApiUrl
output analyticsUrl string = analyticsUrl
output mcpServerUrl string = '${apim.properties.gatewayUrl}/woodgrove-fund-data-mcp/mcp'
output apimSubscriptionName string = agentsSubscription.name
