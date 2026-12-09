# Launch a Forge client directly from its version JSON (bypasses the launcher UI).
# Usage: powershell -File launch_client.ps1 -VersionDir "D:\...\versions\xxx" [-DryRun] [-Foreground]
# NOTE: keep this file ASCII-only. Windows PowerShell 5.1 reads .ps1 as ANSI when
# there is no BOM, so non-ASCII comments can corrupt the script body.

param(
    [Parameter(Mandatory = $true)][string]$VersionDir,
    [string]$MinecraftDir = "",
    [string]$JavaExe = "D:\idea\IntelliJ IDEA 2024.1.7\jbr\bin\java.exe",
    [string]$PlayerName = "Dev",
    [switch]$DryRun,
    [switch]$Foreground
)

$ErrorActionPreference = "Stop"
$VersionDir = (Resolve-Path $VersionDir).Path
if (-not $MinecraftDir) {
    $MinecraftDir = Split-Path (Split-Path $VersionDir -Parent) -Parent
}
$VersionName = Split-Path $VersionDir -Leaf
$JsonPath = Join-Path $VersionDir "$VersionName.json"
if (-not (Test-Path $JsonPath)) { throw "missing $JsonPath" }

$json = Get-Content $JsonPath -Raw -Encoding UTF8 | ConvertFrom-Json
$nativesDir = Join-Path $VersionDir "$VersionName-natives"
$libraryDir = Join-Path $MinecraftDir "libraries"
$assetsDir = Join-Path $MinecraftDir "assets"

function Test-Rules($rules) {
    if (-not $rules) { return $true }
    $allowed = $false
    foreach ($rule in $rules) {
        $match = $true
        $os = $rule.os
        if ($os) {
            if ($os.name -and $os.name -ne "windows") { $match = $false }
            if ($os.arch -and $os.arch -ne "x86_64") { $match = $false }
            if ($os.version) { $match = $false }
        }
        if ($rule.features) { $match = $false }
        if ($match) { $allowed = ($rule.action -eq "allow") }
    }
    return $allowed
}

$cp = New-Object System.Collections.Generic.List[string]
$missing = New-Object System.Collections.Generic.List[string]
foreach ($lib in $json.libraries) {
    if (-not (Test-Rules $lib.rules)) { continue }
    $art = $lib.downloads.artifact
    if (-not $art -or -not $art.path) { continue }
    $full = Join-Path $libraryDir $art.path
    if (Test-Path $full) { $cp.Add($full) } else { $missing.Add($art.path) }
}
$versionJar = Join-Path $VersionDir "$VersionName.jar"
if (Test-Path $versionJar) { $cp.Add($versionJar) } else { $missing.Add("$VersionName.jar") }

if ($missing.Count -gt 0) {
    Write-Host "MISSING $($missing.Count) libraries, first 5:"
    $missing | Select-Object -First 5 | ForEach-Object { Write-Host "   $_" }
}

$vars = @{
    'natives_directory'   = $nativesDir
    'launcher_name'       = 'shoushi'
    'launcher_version'    = '1'
    'classpath'           = ($cp -join ";")
    'classpath_separator' = ';'
    'library_directory'   = $libraryDir
    'version_name'        = $VersionName
    'game_directory'      = $VersionDir
    'assets_root'         = $assetsDir
    'assets_index_name'   = $json.assetIndex.id
    'auth_player_name'    = $PlayerName
    'auth_uuid'           = '00000000000000000000000000000001'
    'auth_access_token'   = '0'
    'clientid'            = ''
    'auth_xuid'           = ''
    'user_type'           = 'legacy'
    'version_type'        = 'release'
}

function Expand-Arg($text) {
    $out = $text
    foreach ($k in $vars.Keys) {
        $out = $out.Replace('${' + $k + '}', [string]$vars[$k])
    }
    return $out
}

$jvmArgs = New-Object System.Collections.Generic.List[string]
$gameArgs = New-Object System.Collections.Generic.List[string]
foreach ($a in $json.arguments.jvm) {
    if ($a -is [string]) { $jvmArgs.Add((Expand-Arg $a)); continue }
    if (Test-Rules $a.rules) { foreach ($v in $a.value) { $jvmArgs.Add((Expand-Arg $v)) } }
}
foreach ($a in $json.arguments.game) {
    if ($a -is [string]) { $gameArgs.Add((Expand-Arg $a)); continue }
    if (Test-Rules $a.rules) { foreach ($v in $a.value) { $gameArgs.Add((Expand-Arg $v)) } }
}

# drop empty values together with the --flag in front of them
function Remove-Empty($list) {
    $out = New-Object System.Collections.Generic.List[string]
    foreach ($a in $list) {
        if ($a -eq '') {
            if ($out.Count -gt 0 -and $out[$out.Count - 1] -like '--*') {
                $out.RemoveAt($out.Count - 1)
            }
            continue
        }
        $out.Add($a)
    }
    return $out
}
$jvmArgs = Remove-Empty $jvmArgs
$gameArgs = Remove-Empty $gameArgs

Write-Host "version  : $VersionName"
Write-Host "mainClass: $($json.mainClass)"
Write-Host "classpath: $($cp.Count) entries"
Write-Host "jvm args : $($jvmArgs.Count)"
Write-Host "game args: $($gameArgs.Count)"

if ($DryRun) {
    Write-Host ($jvmArgs -join ' ')
    Write-Host $json.mainClass
    Write-Host ($gameArgs -join ' ')
    return
}

# Java @argfile: keeps the real command line tiny and avoids all quoting problems.
# In an argfile a backslash escapes, so every argument gets quoted and \ doubled.
# Order matters: JVM options -> main class -> program arguments.
$final = New-Object System.Collections.Generic.List[string]
foreach ($a in $jvmArgs) { $final.Add($a) }
$final.Add($json.mainClass)
foreach ($a in $gameArgs) { $final.Add($a) }

$encodedLines = New-Object System.Collections.Generic.List[string]
foreach ($a in $final) {
    $escaped = $a.Replace('\', '\\').Replace('"', '\"')
    $encodedLines.Add('"' + $escaped + '"')
}

$argFile = Join-Path $VersionDir 'launch-args.txt'
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllLines($argFile, $encodedLines.ToArray(), $utf8NoBom)

Write-Host "argfile  : $argFile"
Write-Host "           $($final.Count) lines"

if ($Foreground) {
    Push-Location $VersionDir
    try {
        & $JavaExe "@$argFile"
        Write-Host "exit code: $LASTEXITCODE"
    } finally {
        Pop-Location
    }
    return
}

$psi = New-Object System.Diagnostics.ProcessStartInfo
$psi.FileName = $JavaExe
$psi.Arguments = '@"' + $argFile + '"'
$psi.WorkingDirectory = $VersionDir
$psi.UseShellExecute = $true
$psi.WindowStyle = 'Hidden'

Write-Host "launching..."
$proc = [System.Diagnostics.Process]::Start($psi)
Write-Host "started pid=$($proc.Id)"
Write-Host "forge log: $(Join-Path $VersionDir 'logs\latest.log')"
