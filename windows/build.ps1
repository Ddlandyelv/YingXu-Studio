#requires -Version 5.1
[CmdletBinding()]
param(
    [string]$OutDir,
    [string]$Packages,
    [string]$Sdk,
    [string]$Tools,
    [string]$Model,
    [switch]$Quick,
    [switch]$Verify,
    [string]$Voice,
    [string]$Reference
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$pythonVersion = '3.12.13'
$sdkVersion = '1.0.3856.49'
$sdkDigest = 'BC0F76EB911B569838DC4AA8F8D325269B966BEDB592863D26211AEF3A099F1A'
$buildRoot = Join-Path $repo 'build'
if (-not $OutDir) { $OutDir = Join-Path $buildRoot 'YingXu' }
$OutDir = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutDir)
if (($Voice -or $Reference) -and -not $Verify) { throw '使用 -Voice 或 -Reference 时请同时指定 -Verify。' }
if (-not [Environment]::Is64BitOperatingSystem) { throw '需要 64 位 Windows。' }
if (-not $Quick -and (Test-Path -LiteralPath $OutDir)) {
    if (-not (Test-Path -LiteralPath $OutDir -PathType Container) -or
        (Get-ChildItem -LiteralPath $OutDir -Force | Select-Object -First 1)) {
        throw '输出目录已有内容，请改用空目录，或指定 -Quick 更新公开版程序。'
    }
}
function Resolve-InputDirectory([string]$PathValue) {
    if (-not (Test-Path -LiteralPath $PathValue -PathType Container)) { throw "目录不存在 $PathValue" }
    return (Resolve-Path -LiteralPath $PathValue).Path
}
function Invoke-BuildProgram([string]$Program, [string[]]$Arguments) {
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "构建步骤失败，工具 $Program 返回 $LASTEXITCODE。" }
}
$uv = (Get-Command uv.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$localPython = Join-Path $buildRoot 'python'
$py = Join-Path $localPython "cpython-$pythonVersion-windows-x86_64-none\python.exe"
if (-not (Test-Path -LiteralPath $py -PathType Leaf)) {
    try {
        $py = & $uv python find --managed-python --no-python-downloads --no-project $pythonVersion 2>$null
        if ($LASTEXITCODE -ne 0) { $py = $null }
    } catch { $py = $null }
}
if (-not $py) {
    Invoke-BuildProgram $uv @('python','install','--no-bin','--no-registry','--install-dir',$localPython,$pythonVersion)
    $py = Get-ChildItem -LiteralPath $localPython -Filter "cpython-$pythonVersion-windows-x86_64-none" -Directory |
        ForEach-Object { Join-Path $_.FullName 'python.exe' } | Select-Object -First 1
}
if (-not $py -or -not (Test-Path -LiteralPath $py -PathType Leaf)) { throw "未找到独立 CPython $pythonVersion x64。" }
$arguments = @('-I','-B','-X','utf8',(Join-Path $PSScriptRoot 'build.py'),'--out',$OutDir)
if ($Quick) {
    $arguments += '--quick'
} else {
    if ($Tools) {
        $Tools = Resolve-InputDirectory $Tools
        $arguments += @('--tools',$Tools)
    }
    foreach ($name in @('ffmpeg.exe','ffprobe.exe')) {
        if ($Tools) {
            if (-not (Test-Path -LiteralPath (Join-Path $Tools $name) -PathType Leaf)) { throw "指定目录缺少 $name。" }
        } elseif (-not (Get-Command $name -CommandType Application -ErrorAction SilentlyContinue)) {
            throw "需要 $name，请将工具加入 PATH 或用 -Tools 指定目录。"
        }
    }
    if (-not $Packages) {
        $Packages = Join-Path $buildRoot 'packages'
        if (-not (Test-Path -LiteralPath $Packages -PathType Container) -or
            -not (Get-ChildItem -LiteralPath $Packages -Force | Select-Object -First 1)) {
            Invoke-BuildProgram $uv @('pip','install','--python',$py,'--target',$Packages,
                '--no-deps','-r',(Join-Path $PSScriptRoot 'requirements-lock.txt'))
        }
    }
    $Packages = Resolve-InputDirectory $Packages
    if (-not $Sdk) {
        $Sdk = Join-Path $buildRoot "WebView2-$sdkVersion"
        if (-not (Test-Path -LiteralPath $Sdk -PathType Container)) {
            New-Item -ItemType Directory -Path $buildRoot -Force | Out-Null
            $archive = Join-Path $buildRoot "WebView2-$sdkVersion.zip"
            $uri = "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/$sdkVersion/microsoft.web.webview2.$sdkVersion.nupkg"
            if (-not (Test-Path -LiteralPath $archive -PathType Leaf)) {
                Invoke-WebRequest -Uri $uri -OutFile $archive -UseBasicParsing
            }
            if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $sdkDigest) {
                throw "WebView2 SDK 文件校验失败，请核对 $archive。"
            }
            Expand-Archive -LiteralPath $archive -DestinationPath $Sdk
        }
    }
    $Sdk = Resolve-InputDirectory $Sdk
    $arguments += @('--packages',$Packages,'--sdk',$Sdk)
}
if ($Model) { $arguments += @('--model',(Resolve-InputDirectory $Model)) }
Invoke-BuildProgram $py $arguments
if ($Verify) {
    $runtime = Join-Path $OutDir 'Runtime\python.exe'
    $verifyArgs = @('-I','-B','-X','utf8',(Join-Path $PSScriptRoot 'verify.py'),$OutDir)
    if ($Voice) { $verifyArgs += (Resolve-Path -LiteralPath $Voice).Path }
    if ($Reference) { $verifyArgs += @('--reference',(Resolve-InputDirectory $Reference)) }
    Invoke-BuildProgram $runtime $verifyArgs
}
