targetScope = 'resourceGroup'

@description('Existing Container Apps environment in this resource group.')
param managedEnvironmentName string

@description('Existing user-assigned identity resource ID with AcrPull on the registry.')
param userAssignedIdentityId string

@description('Existing ACR login server, for example registry.azurecr.io.')
param registryServer string

@description('Immutable image reference built from the staged Contoso Benefits tool-service context.')
param image string

@description('New, separate app name; do not use an existing scenario app name.')
param appName string = 'ca-contoso-demo-tools'

@description('Location of the existing Container Apps environment.')
param location string = resourceGroup().location

@secure()
@minLength(32)
@description('Random mock-tool access token. Match the Foundry project connection; never put it in source control.')
param mockApiKey string

@secure()
@description('Optional existing Application Insights connection string.')
param applicationInsightsConnectionString string = ''

@description('Optional APIM base URL routing healthz, mcp, knowledge and reports to this app. Empty uses ACA ingress.')
param publicBaseUrl string = ''

@description('Optional existing APIM service in this resource group. Creates only the dedicated contoso-demo API.')
param apimServiceName string = ''

resource environment 'Microsoft.App/managedEnvironments@2025-01-01' existing = {
  name: managedEnvironmentName
}

resource apim 'Microsoft.ApiManagement/service@2024-05-01' existing = if (!empty(apimServiceName)) {
  name: apimServiceName
}

var backendUrl = 'https://${appName}.${environment.properties.defaultDomain}'
var baseUrl = !empty(apimServiceName)
  ? '${apim!.properties.gatewayUrl}/contoso-demo'
  : (!empty(publicBaseUrl) ? publicBaseUrl : backendUrl)

resource tools 'Microsoft.App/containerApps@2025-01-01' = {
  name: appName
  location: location
  tags: {
    workload: 'contoso-benefits-demo'
    dataClassification: 'synthetic-only'
  }
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${userAssignedIdentityId}': {}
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
          identity: userAssignedIdentityId
        }
      ]
      secrets: concat([
        {
          name: 'mock-api-key'
          value: mockApiKey
        }
      ], !empty(applicationInsightsConnectionString) ? [
        {
          name: 'application-insights'
          value: applicationInsightsConnectionString
        }
      ] : [])
    }
    template: {
      scale: {
        minReplicas: 1
        maxReplicas: 1
      }
      containers: [
        {
          name: 'tools'
          image: image
          resources: {
            cpu: json('0.5')
            memory: '1Gi'
          }
          env: concat([
            {
              name: 'CONTOSO_MOCK_API_KEY'
              secretRef: 'mock-api-key'
            }
            {
              name: 'CONTOSO_MOCK_BASE_URL'
              value: baseUrl
            }
            {
              name: 'CONTOSO_MOCK_ALLOWED_HOSTS'
              value: '${appName}.${environment.properties.defaultDomain}'
            }
          ], !empty(applicationInsightsConnectionString) ? [
            {
              name: 'APPLICATIONINSIGHTS_CONNECTION_STRING'
              secretRef: 'application-insights'
            }
          ] : [])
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

resource toolsApi 'Microsoft.ApiManagement/service/apis@2024-05-01' = if (!empty(apimServiceName)) {
  parent: apim
  name: 'contoso-demo-tools'
  properties: {
    displayName: 'Contoso Benefits synthetic demo tools'
    path: 'contoso-demo'
    protocols: [ 'https' ]
    serviceUrl: backendUrl
    subscriptionRequired: false
  }
}

// The bearer header is verified by the backend and forwarded unchanged.
// No shared API/product policies or existing scenario routes are modified.
resource operations 'Microsoft.ApiManagement/service/apis/operations@2024-05-01' = [
  for operation in [
    { name: 'mcp-post', method: 'POST', path: '/mcp' }
    { name: 'mcp-get', method: 'GET', path: '/mcp' }
    { name: 'mcp-delete', method: 'DELETE', path: '/mcp' }
    { name: 'documents', method: 'GET', path: '/*' }
  ]: if (!empty(apimServiceName)) {
    parent: toolsApi
    name: operation.name
    properties: {
      displayName: operation.name
      method: operation.method
      urlTemplate: operation.path
      responses: []
    }
  }
]

resource policy 'Microsoft.ApiManagement/service/apis/policies@2024-05-01' = if (!empty(apimServiceName)) {
  parent: toolsApi
  name: 'policy'
  properties: {
    format: 'rawxml'
    value: '<policies><inbound><base /><rate-limit-by-key calls="120" renewal-period="60" counter-key="@(context.Api.Id)" /></inbound><backend><forward-request timeout="90" buffer-response="false" /></backend><outbound><base /></outbound><on-error><base /></on-error></policies>'
  }
}

output baseUrl string = baseUrl
output mcpEndpoint string = '${baseUrl}/mcp'
output containerAppName string = tools.name
