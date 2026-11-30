param([string]$Namespace = 'rhds')
$ErrorActionPreference = 'Stop'
$existing = & kubectl -n $Namespace get secret rhds-auth --ignore-not-found -o name
if ($LASTEXITCODE -ne 0) { throw 'Cannot inspect rhds-auth; check cluster context and namespace' }
if ($existing) {
    Write-Host 'rhds-auth already exists; keeping the current JWT signing secret.'
    return
}
$randomBytes = New-Object byte[] 64
$generator = [System.Security.Cryptography.RandomNumberGenerator]::Create()
try { $generator.GetBytes($randomBytes) } finally { $generator.Dispose() }
$manifest = @{
    apiVersion = 'v1'; kind = 'Secret'
    metadata = @{ name = 'rhds-auth'; namespace = $Namespace }
    type = 'Opaque'
    data = @{ JWT_SECRET = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes([Convert]::ToBase64String($randomBytes))) }
}
# Send via stdin so the key is not a command-line argument or a tracked file.
$manifest | ConvertTo-Json -Depth 10 | kubectl create -f -
if ($LASTEXITCODE -ne 0) { throw 'Failed to create rhds-auth' }
