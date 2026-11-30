param(
    [string]$OutputDirectory = 'dist/portable',
    [ValidateSet('all', 'build', 'archive', 'desktop-core', 'desktop-workflows')]
    [string]$Phase = 'all'
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true

if ($Phase -in 'all', 'build') {
    npm.cmd run package:portable -- --out $OutputDirectory
}
if ($Phase -eq 'build') { return }

$outputPath = (Resolve-Path -LiteralPath $OutputDirectory).Path
$version = (Get-Content package.json -Raw | ConvertFrom-Json).version
if ($Phase -in 'all', 'archive') {
    node tests/run-suite.mjs portable --archive-dir $outputPath
    $env:NBTCREATOR_TEST_AGENT_ARCHIVE = Join-Path $outputPath "NBTCreator-Agent-$version-windows-x64.zip"
    try {
        node tests/run-suite.mjs --prebuilt mcp
    } finally {
        Remove-Item Env:NBTCREATOR_TEST_AGENT_ARCHIVE
    }
}
if ($Phase -eq 'archive') { return }

$desktopPath = $outputPath
$unpacked = $null
try {
    if ($Phase -ne 'all') {
        $unpacked = Join-Path $outputPath ("verify-$Phase-" + [guid]::NewGuid().ToString('N'))
        $archive = Join-Path $outputPath "NBTCreator-$version-windows-x64-portable.zip"
        python -B scripts/release/portable-archive.py unpack --source $archive --output $unpacked
        $desktopPath = $unpacked
    }
    $env:NBTCREATOR_TEST_EXE = (Resolve-Path -LiteralPath (
        Join-Path $desktopPath 'NBTCreator-win32-x64/NBTCreator.exe'
    )).Path
    Remove-Item Env:NBTCREATOR_PYTHON -ErrorAction SilentlyContinue
    if ($Phase -in 'all', 'desktop-core') {
        node tests/run-suite.mjs desktop
        node tests/run-suite.mjs --prebuilt mcp-desktop
        node tests/run-suite.mjs --desktop-only updates
        node tests/run-suite.mjs api-desktop
        node tests/run-suite.mjs --desktop-only protection
        node tests/run-suite.mjs --desktop-only walk
    }
    if ($Phase -in 'all', 'desktop-workflows') {
        node tests/desktop/prompt-archive-desktop.mjs
        node tests/desktop/mesh-scheduling-desktop.mjs
        node tests/desktop/workspace-api-desktop.mjs
        node tests/run-suite.mjs --desktop-only feedback-tasks
        node tests/run-suite.mjs --desktop-only batches
        node tests/run-suite.mjs --desktop-only selection-edit
        node tests/run-suite.mjs --desktop-only retrieval
        node tests/run-suite.mjs --desktop-only agent-return
    }
} finally {
    if ($unpacked -and (Test-Path -LiteralPath $unpacked -PathType Container)) {
        $resolved = (Resolve-Path -LiteralPath $unpacked).Path
        if ([IO.Path]::GetDirectoryName($resolved) -ne $outputPath) {
            throw "Portable verification directory is outside the output directory: $resolved"
        }
        Remove-Item -LiteralPath $resolved -Recurse -Force
    }
}
