param(
    [Parameter(Mandatory = $true)][string]$Registry,
    [string]$Tag = 'k8s-001',
    [string]$Platform = 'linux/amd64',
    [switch]$Push
)
$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../../..')).Path
$Registry = $Registry.TrimEnd('/')
if ($Registry -match '^https?://' -or $Registry -match '\s') { throw 'Invalid image registry prefix' }
$builds = @(
    @{ Name = 'user-service'; Context = 'src/BE'; File = 'src/BE/user-service/Dockerfile' },
    @{ Name = 'driver-service'; Context = 'src/BE'; File = 'src/BE/driver-service/Dockerfile' },
    @{ Name = 'pricing-service'; Context = 'src/BE'; File = 'src/BE/pricing-service/Dockerfile' },
    @{ Name = 'trip-service'; Context = 'src/BE'; File = 'src/BE/trip-service/Dockerfile' },
    @{ Name = 'matching-service'; Context = '.'; File = 'src/BE/matching-service/Dockerfile' },
    @{ Name = 'frontend'; Context = 'src/FE'; File = 'src/FE/Dockerfile' },
    @{ Name = 'service-auth'; Context = 'deploy/local-auth'; File = 'deploy/local-auth/Dockerfile' }
)
foreach ($build in $builds) {
    $image = "$Registry/$($build.Name):$Tag"
    $buildArguments = @('buildx', 'build', '--platform', $Platform, '--tag', $image, '--file', (Join-Path $repoRoot $build.File))
    if ($Push) { $buildArguments += '--push' } else { $buildArguments += '--load' }
    $buildArguments += (Join-Path $repoRoot $build.Context)
    & docker @buildArguments
    if ($LASTEXITCODE -ne 0) { throw "Image build failed: $image" }
}
