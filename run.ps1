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
    if ((-not $env:RUNTIME_GUARD_MODEL) -and (Test-Path -LiteralPath 'models/local-qwen.json')) {
        $cpuModelConfig = Get-Content -LiteralPath 'models/local-qwen.json' -Raw | ConvertFrom-Json
        if (Test-Path -LiteralPath $cpuModelConfig.directory) { $env:RUNTIME_GUARD_MODEL = (Resolve-Path -LiteralPath 'models/local-qwen.json').Path }
    }
    if ((-not $env:RUNTIME_GUARD_GPU_MODEL) -and (Test-Path -LiteralPath 'models/local-gpu.json')) {
        $gpuModelConfig = Get-Content -LiteralPath 'models/local-gpu.json' -Raw | ConvertFrom-Json
        if ((Test-Path -LiteralPath $gpuModelConfig.model) -and (Test-Path -LiteralPath $gpuModelConfig.runtime)) { $env:RUNTIME_GUARD_GPU_MODEL = (Resolve-Path -LiteralPath 'models/local-gpu.json').Path }
    }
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
