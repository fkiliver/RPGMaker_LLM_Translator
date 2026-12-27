param(
    [Parameter(Mandatory=$true)][string]$Bundle,
    [switch]$Verify
)

# Build an optional, .NET Framework-only launcher after both independent EXEs are ready.
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$bundlePath = (Resolve-Path -LiteralPath $Bundle).Path
$fx = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
$compiler = Join-Path $fx 'csc.exe'
if (!(Test-Path -LiteralPath $compiler -PathType Leaf)) { throw 'Requires Windows x64 and .NET Framework 4.8' }

function Get-ToolIdentity([string]$Folder, [string]$Pattern) {
    $tools = @(Get-ChildItem -LiteralPath (Join-Path $bundlePath $Folder) -File -Filter $Pattern)
    if ($tools.Count -ne 1) { throw "Expected one $Pattern under $Folder" }
    return @{
        file = Join-Path $Folder $tools[0].Name
        hash = (Get-FileHash -LiteralPath $tools[0].FullName -Algorithm SHA256).Hash
    }
}

$identity = @{
    rpg = Get-ToolIdentity 'RPGMaker' 'RPGMaker-Workbench-v*-win-x64.exe'
    unity = Get-ToolIdentity 'SakuraTranslator' 'SakuraTranslator-Assistant-v*-win-x64.exe'
}
$temp = Join-Path ([IO.Path]::GetTempPath()) ('game-tools-' + [guid]::NewGuid().ToString('N') + '.json')
# Keep this script compatible with Windows PowerShell's default ANSI script decoding.
$name = -join ([char[]]@(0x6E38,0x620F,0x7FFB,0x8BD1,0x52A9,0x624B))
$output = Join-Path $bundlePath "$name.exe"
if ($Verify) { $output = Join-Path $bundlePath 'LauncherTests.exe' }
if (Test-Path -LiteralPath $output) { throw "Output exists. Use a new directory." }

$kind = if ($Verify) { 'exe' } else { 'winexe' }
$flags = @('/nologo','/optimize+','/platform:x64','/codepage:65001',"/target:$kind","/out:$output",
           '/reference:System.Xaml.dll','/reference:System.Web.Extensions.dll','/reference:System.Windows.Forms.dll')
foreach ($lib in @('PresentationCore','PresentationFramework','WindowsBase')) {
    $flags += "/reference:$fx\WPF\$lib.dll"
}
$flags += @("/resource:$temp,tools.json","/resource:$root\launcher\Main.xaml,Main.xaml",
            "/resource:$root\web\art.png,art.png","$root\launcher\Launcher.cs")
if ($Verify) { $flags += @('/main:LauncherTests',"$root\launcher\LauncherTests.cs") }
try {
    [IO.File]::WriteAllText($temp, ($identity | ConvertTo-Json -Depth 4 -Compress), [Text.Encoding]::UTF8)
    & $compiler @flags
    if ($LASTEXITCODE -ne 0) { throw 'Could not compile launcher.' }
    if ($Verify) {
        & $output
        if ($LASTEXITCODE -ne 0) { throw 'Launcher tests failed.' }
    }
    Get-FileHash -LiteralPath $output -Algorithm SHA256
} finally {
    if (Test-Path -LiteralPath $temp -PathType Leaf) { Remove-Item -LiteralPath $temp }
    if ($Verify -and (Test-Path -LiteralPath $output -PathType Leaf)) { Remove-Item -LiteralPath $output }
}
