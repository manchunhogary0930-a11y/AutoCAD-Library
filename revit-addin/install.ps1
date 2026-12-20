<#
.SYNOPSIS
  Builds the PlanSync add-in and installs it for the current Windows user.
.EXAMPLE
  .\install.ps1 -RevitVersion 2024
  .\install.ps1 -RevitVersion 2025 -Uninstall
#>
param(
    [ValidateSet('2024', '2025', '2026')]
    [string]$RevitVersion = '2024',
    [switch]$Uninstall
)
$ErrorActionPreference = 'Stop'

$addins = Join-Path $env:APPDATA "Autodesk\Revit\Addins\$RevitVersion"
$target = Join-Path $addins 'PlanSync'
$manifest = Join-Path $addins 'PlanSync.addin'

if ($Uninstall) {
    if (Test-Path $manifest) { Remove-Item $manifest }
    if (Test-Path $target) { Remove-Item $target -Recurse }
    Write-Host "Removed PlanSync from Revit $RevitVersion. Restart Revit."
    return
}

$project = Join-Path $PSScriptRoot 'src\PlanSync.Revit\PlanSync.Revit.csproj'
dotnet build $project -c Release "-p:RevitVersion=$RevitVersion"
if ($LASTEXITCODE -ne 0) { throw "Build failed." }

$out = Join-Path $PSScriptRoot "src\PlanSync.Revit\bin\Release\R$RevitVersion"
New-Item -ItemType Directory -Force -Path $target | Out-Null
Copy-Item (Join-Path $out 'PlanSync.Revit.dll') $target -Force
Copy-Item (Join-Path $out 'PlanSync.Revit.pdb') $target -Force -ErrorAction SilentlyContinue
Copy-Item (Join-Path $out 'PlanSync.addin') $manifest -Force

Write-Host "Installed PlanSync for Revit ${RevitVersion}:"
Write-Host "  $manifest"
Write-Host "  $target\PlanSync.Revit.dll"
Write-Host "Start Revit, choose 'Always Load' when asked, then use Add-Ins > PlanSync > Connect."
