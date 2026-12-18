// Microsoft Foundry for the investment research assistant (spec 022).
//
// Deployed by infra/foundry/setup.py, never by CI. The parameters are rendered from the
// settings, so this file holds no model, region, severity or amount of its own. The
// constants below are Azure's own names and are not business values.

targetScope = 'resourceGroup'

// Key access: off in the end (ADR-0015). Only the first deployment of a new account
// turns it on, because Azure refuses to create an account with it off.
param disableLocalAuth bool

@description('Azure region of the resource.')
param location string

@description('Name of the Foundry resource. It is also the start of its endpoint.')
param accountName string

@description('Name of the Foundry project inside the resource.')
param projectName string

type deploymentSpec = {
  @description('Name of the deployment, which is the model name the app passes.')
  name: string
  @description('The model to deploy.')
  model: string
  @description('Deployment type, as Azure names it.')
  sku: string
  @description('Capacity in thousands of tokens per minute.')
  capacity: int
}

@description('One deployment for each distinct model.')
param deployments deploymentSpec[]

@description('Name of the custom guardrail that every deployment uses.')
param guardrailName string

@description('Monthly budget of the resource group, as plain text.')
param budgetAmount string

@description('Whole percent of the budget at which the first warning goes out.')
param budgetWarnPercent int

@description('E-mail address that receives the budget alerts.')
param budgetRecipient string

@description('First day of the budget, as YYYY-MM-DD. A rerun passes the existing one.')
param budgetStartDate string

@description('Object id of the maintainer, who signs in with az login.')
param maintainerObjectId string

@description('Object id of the identity that the live-evals workflow signs in as.')
param evaluationObjectId string

@description('Severity at which the content filters block, on input and output.')
param filterSeverity string

// Azure kind of a Foundry resource, which can hold projects and model deployments.
var foundryKind = 'AIServices'
// The only pricing tier of the kind.
var foundryTier = 'S0'
// The guardrail starts from Microsoft's default policy, version 2 (ADR-0012).
var guardrailBase = 'Microsoft.DefaultV2'
// The content filters that use the configured severity.
var harmFilters = [
  'Hate'
  'Sexual'
  'Violence'
  'Selfharm'
]
var harmSources = [
  'Prompt'
  'Completion'
]
// Prompt shields: user prompt attack and document attack, on input only.
var shieldFilters = [
  'Jailbreak'
  'Indirect Attack'
]
var harmContentFilters = flatten(map(harmFilters, name => map(harmSources, source => {
  name: name
  enabled: true
  blocking: true
  severityThreshold: filterSeverity
  source: source
})))
var shieldContentFilters = map(shieldFilters, name => {
  name: name
  enabled: true
  blocking: true
  source: 'Prompt'
})
// Azure's fixed ids of the two built-in roles. Nothing broader is assigned (ADR-0015).
// Cognitive Services User: call the models of the resource, on the resource.
var cognitiveServicesUserRole = 'a97b65f3-24c7-4388-baec-2e87135dc908'
// Azure AI User: use the project, on the project.
var azureAiUserRole = '53ca6127-db72-4b80-b1b0-d745d6d5456d'
// The name of the budget. infra/foundry/setup.py reads it back under the same name.
var budgetName = 'foundry-monthly'
// The second alert goes out when the whole budget is spent.
var budgetCapPercent = 100
// The OpenAI format covers the gpt models.
var modelFormat = 'OpenAI'
// Keeps a deployment on its model version until that version expires, so that results
// do not change when Azure makes a new version the default.
var versionUpgrade = 'OnceCurrentVersionExpired'

resource account 'Microsoft.CognitiveServices/accounts@2026-11-01' = {
  name: accountName
  location: location
  kind: foundryKind
  sku: {
    name: foundryTier
  }
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    // Lets the resource hold projects
    allowProjectManagement: true
    customSubDomainName: accountName
    // Key access is off in the end: only Entra ID sign-in works (ADR-0015)
    disableLocalAuth: disableLocalAuth
    publicNetworkAccess: 'Enabled'
  }
}

// Azure accepts one operation at a time on an account (RequestConflict otherwise), so the
// project waits for the policy and every model deployment instead of running beside them.
resource project 'Microsoft.CognitiveServices/accounts/projects@2026-11-01' = {
  parent: account
  name: projectName
  location: location
  identity: {
    type: 'SystemAssigned'
  }
  properties: {}
  dependsOn: [
    modelDeployments
  ]
}

resource guardrail 'Microsoft.CognitiveServices/accounts/raiPolicies@2026-11-01' = {
  parent: account
  name: guardrailName
  properties: {
    basePolicyName: guardrailBase
    mode: 'Blocking'
    contentFilters: concat(harmContentFilters, shieldContentFilters)
  }
}

// Deployments of one resource are created one after the other, which Azure requires.
@batchSize(1)
resource modelDeployments 'Microsoft.CognitiveServices/accounts/deployments@2026-11-01' = [
  for item in deployments: {
    parent: account
    name: item.name
    sku: {
      name: item.sku
      capacity: item.capacity
    }
    properties: {
      model: {
        format: modelFormat
        name: item.model
      }
      // The policy's name, which also makes Azure create the policy first
      raiPolicyName: guardrail.name
      versionUpgradeOption: versionUpgrade
    }
  }
]

resource maintainerOnAccount 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: account
  name: guid(account.id, maintainerObjectId, cognitiveServicesUserRole)
  properties: {
    principalId: maintainerObjectId
    principalType: 'User'
    roleDefinitionId: subscriptionResourceId(
      'Microsoft.Authorization/roleDefinitions',
      cognitiveServicesUserRole
    )
  }
}

resource evaluationOnAccount 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: account
  name: guid(account.id, evaluationObjectId, cognitiveServicesUserRole)
  properties: {
    principalId: evaluationObjectId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId(
      'Microsoft.Authorization/roleDefinitions',
      cognitiveServicesUserRole
    )
  }
}

resource evaluationOnProject 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: project
  name: guid(project.id, evaluationObjectId, azureAiUserRole)
  properties: {
    principalId: evaluationObjectId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId(
      'Microsoft.Authorization/roleDefinitions',
      azureAiUserRole
    )
  }
}

resource budget 'Microsoft.Consumption/budgets@2026-06-01' = {
  name: budgetName
  properties: {
    category: 'Cost'
    amount: json(budgetAmount)
    timeGrain: 'Monthly'
    timePeriod: {
      startDate: '${budgetStartDate}T00:00:00Z'
    }
    notifications: {
      warning: {
        enabled: true
        operator: 'GreaterThan'
        threshold: budgetWarnPercent
        thresholdType: 'Actual'
        contactEmails: [
          budgetRecipient
        ]
      }
      cap: {
        enabled: true
        operator: 'GreaterThan'
        threshold: budgetCapPercent
        thresholdType: 'Actual'
        contactEmails: [
          budgetRecipient
        ]
      }
    }
  }
}

@description('The endpoint of the resource, for the maintainer\'s .env. It is no secret.')
output endpoint string = account.properties.endpoint
