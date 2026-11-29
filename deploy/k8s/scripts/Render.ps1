param(
    [Parameter(Mandatory = $true)][string]$Registry,
    [ValidateSet('dev', 'ha')][string]$Profile = 'dev',
    [string]$Tag = 'k8s-001',
    [string]$StorageClass = '',
    [string]$Namespace = 'rhds',
    [string]$Domain = 'ride.example.com',
    [string]$GatewayClass = 'envoy',
    [string]$ImagePullSecret = ''
)
$ErrorActionPreference = 'Stop'
$k8sRoot = Split-Path $PSScriptRoot -Parent
$Registry = $Registry.TrimEnd('/')
if ($Registry -match '^https?://' -or $Registry -match '\s') {
    throw 'Registry must be an image prefix such as ghcr.io/my-team/rhds, without https://.'
}
$utf8 = New-Object System.Text.UTF8Encoding($false)
$outputDirectory = Join-Path $k8sRoot ".rendered/$Profile"
New-Item -ItemType Directory -Force -Path $outputDirectory | Out-Null
$imageNames = @('user-service', 'driver-service', 'pricing-service', 'trip-service', 'matching-service', 'frontend', 'service-auth')
foreach ($stage in @('infra', 'migrations', 'apps', 'edge')) {
    $overlayDirectory = Join-Path $outputDirectory ".overlay-$stage"
    New-Item -ItemType Directory -Force -Path $overlayDirectory | Out-Null
    $source = "../../../overlays/$Profile/$stage"
    $patches = @()
    if ($stage -eq 'infra') {
        # Nested bases already have a namespace; explicitly rewrite the RBAC subject.
        $patches += @{
            target = @{ kind = 'RoleBinding'; name = 'service-token-refresher' }
            patch = (ConvertTo-Json -InputObject @(@{
                op = 'replace'; path = '/subjects/0/namespace'; value = $Namespace
            }) -Compress)
        }
    }
    if ($ImagePullSecret) {
        foreach ($kind in @('Deployment', 'Job')) {
            $patches += @{
                target = @{ kind = $kind }
                patch = (ConvertTo-Json -InputObject @(@{
                    op = 'add'; path = '/spec/template/spec/imagePullSecrets'
                    value = @(@{ name = $ImagePullSecret })
                }) -Depth 10 -Compress)
            }
        }
    }
    if ($StorageClass) {
        $patches += @{
            target = @{ group = 'postgresql.cnpg.io'; version = 'v1'; kind = 'Cluster' }
            patch = (ConvertTo-Json -InputObject @(@{ op = 'add'; path = '/spec/storage/storageClass'; value = $StorageClass }) -Compress)
        }
        $patches += @{
            target = @{ group = 'kafka.strimzi.io'; version = 'v1'; kind = 'KafkaNodePool' }
            patch = (ConvertTo-Json -InputObject @(@{ op = 'add'; path = '/spec/storage/class'; value = $StorageClass }) -Compress)
        }
        $patches += @{
            target = @{ version = 'v1'; kind = 'PersistentVolumeClaim' }
            patch = (ConvertTo-Json -InputObject @(@{ op = 'add'; path = '/spec/storageClassName'; value = $StorageClass }) -Compress)
        }
        $patches += @{
            target = @{ group = 'apps'; version = 'v1'; kind = 'StatefulSet'; name = 'redis' }
            patch = (ConvertTo-Json -InputObject @(@{ op = 'add'; path = '/spec/volumeClaimTemplates/0/spec/storageClassName'; value = $StorageClass }) -Compress)
        }
    }
    if ($stage -eq 'edge') {
        $patches += @{
            target = @{ kind = 'Gateway'; name = 'rhds-web' }
            patch = (ConvertTo-Json -InputObject @(
                @{ op = 'replace'; path = '/spec/gatewayClassName'; value = $GatewayClass },
                @{ op = 'replace'; path = '/spec/listeners/0/hostname'; value = $Domain },
                @{ op = 'replace'; path = '/spec/listeners/1/hostname'; value = $Domain }
            ) -Compress)
        }
        $patches += @{
            target = @{ kind = 'HTTPRoute' }
            patch = (ConvertTo-Json -InputObject @(@{ op = 'replace'; path = '/spec/hostnames/0'; value = $Domain }) -Compress)
        }
    }
    $configuration = @{
        apiVersion = 'kustomize.config.k8s.io/v1beta1'
        kind = 'Kustomization'
        namespace = $Namespace
        resources = @($source)
        images = @($imageNames | ForEach-Object { @{ name = "rhds/$_"; newName = "$Registry/$_"; newTag = $Tag } })
        patches = $patches
    }
    [System.IO.File]::WriteAllText((Join-Path $overlayDirectory 'kustomization.yaml'), (ConvertTo-Json -InputObject $configuration -Depth 50), $utf8)
    $rendered = & kubectl kustomize $overlayDirectory --load-restrictor LoadRestrictionsNone
    if ($LASTEXITCODE -ne 0) { throw "Cannot render $stage" }
    $outputFile = Join-Path $outputDirectory "$stage.yaml"
    [System.IO.File]::WriteAllText($outputFile, (($rendered -join "`n") + "`n"), $utf8)
    Write-Host "Rendered $outputFile"
}
Write-Host 'Rendering complete. No resources have been applied to a cluster.'
