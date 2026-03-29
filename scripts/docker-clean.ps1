$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $projectRoot

docker compose --profile demo down --remove-orphans --rmi local
docker compose --profile internal-lite down --remove-orphans --rmi local
docker compose --profile deploy down --remove-orphans --rmi local

if (Test-Path ".runtime") {
    Remove-Item ".runtime" -Recurse -Force
}

Write-Host "Docker runtime for Hidden Service Miner cleaned."
