param(
    [ValidateSet('serve','test','compare','run','verify','metrics','list','inspect','replay','halt','resume','pin-model','pin-gpu-model')]
    [string]$Command = 'serve',
    [switch]$RulesOnly,
    [string]$Manifest = 'models/local-gpu.json',
    [int]$Port = 8765,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$Arguments
)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$configPath = Join-Path $PSScriptRoot 'local-runtime.json'
$pythonPath = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
$dependencies = $null
if (Test-Path -LiteralPath $configPath) {
    $runtimeConfig = Get-Content -LiteralPath $configPath -Raw | ConvertFrom-Json
    $pythonPath = $runtimeConfig.python
    $dependencies = $runtimeConfig.dependencies
} elseif (-not (Test-Path -LiteralPath $pythonPath)) {
    $pythonPath = (Get-Command python -ErrorAction Stop).Source
}
$env:PYTHONPATH = (@($PSScriptRoot, $dependencies, $env:PYTHONPATH) | Where-Object { $_ }) -join [IO.Path]::PathSeparator
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
if ($Command -eq 'test') {
    if (Test-Path -LiteralPath 'models/local-qwen.json') { $env:RUNTIME_GUARD_MODEL = (Resolve-Path -LiteralPath 'models/local-qwen.json').Path }
    if (Test-Path -LiteralPath 'models/local-gpu.json') { $env:RUNTIME_GUARD_GPU_MODEL = (Resolve-Path -LiteralPath 'models/local-gpu.json').Path }
    & $pythonPath -m pytest @Arguments
} else {
    $cliArguments = @('-m', 'runtime_guard')
    if ($RulesOnly) { $cliArguments += '--rules-only' }
    elseif (Test-Path -LiteralPath $Manifest) { $cliArguments += @('--manifest', $Manifest, '--timeout', '90') }
    $cliArguments += $Command
    if ($Command -eq 'serve') { $cliArguments += @('--port', [string]$Port) }
    & $pythonPath @cliArguments @Arguments
}
exit $LASTEXITCODE
