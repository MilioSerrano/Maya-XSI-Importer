# Installs the maya_xsi_importer module into %USERPROFILE%\Documents\maya\modules
# so Maya 2024-2027 automatically discovers both `xsi_translator.py` and `maya_xsi`.
$ErrorActionPreference = 'Stop'
$modRoot = (Resolve-Path $PSScriptRoot).Path.Replace('\', '/')
$targetDir = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'maya\modules'
New-Item -ItemType Directory -Force -Path $targetDir | Out-Null
$modFile = Join-Path $targetDir 'maya_xsi_importer.mod'
$content = @"
+ maya_xsi_importer 1.0.0 $modRoot
plug-ins: plug-ins
scripts: scripts
"@
Set-Content -Path $modFile -Value $content -Encoding ASCII
Write-Host "Installed Maya module file: $modFile"
Write-Host "Next steps in Maya 2024-2027:"
Write-Host "  1. Open Windows > Settings/Preferences > Plug-in Manager and enable 'xsi_translator.py'."
Write-Host "  2. Use File > Import... (Softimage XSI) OR run in Python Script Editor:"
Write-Host "     import maya_xsi; maya_xsi.show_ui()"
