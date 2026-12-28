param(
    [string]$Python = "python",
    [string]$UnityRoot = (Join-Path $PSScriptRoot "..\..\SakuraTranslator"),
    [string]$Output = (Join-Path $PSScriptRoot "..\dist\Studio"),
    [string]$WorkRoot = ([IO.Path]::GetTempPath()),
    [string]$Packages = "",
    [switch]$Verify
)

$ErrorActionPreference = "Stop"
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "..")).Path
$UnityRoot = (Resolve-Path -LiteralPath $UnityRoot).Path
$Output = [IO.Path]::GetFullPath($Output)
# PowerShell may find both the active interpreter and the Windows Store alias.
$Python = (Get-Command -Name $Python -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$name = 'Sakura Studio'
$file = Join-Path $Output "$name.exe"
if (Test-Path -LiteralPath $file) { throw "Select a new output directory." }
if (!(Test-Path -LiteralPath (Join-Path $UnityRoot "desktop\policy.py"))) { throw "Missing Unity desktop core." }
$work = Join-Path ([IO.Path]::GetFullPath($WorkRoot)) ("studio-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $Output,$work -Force | Out-Null
$previous = $env:SAKURA_TRANSLATOR_ROOT
$env:SAKURA_TRANSLATOR_ROOT = $UnityRoot
Push-Location $root
try {
    $version = & $Python -c "import sys,PyInstaller,PySide6.QtSvg,requests,httpx,pydantic,tqdm,studio; assert sys.platform=='win32' and sys.maxsize>2**32; assert studio.APP_NAME==sys.argv[1]; print(studio.VERSION)" $name
    if ($LASTEXITCODE -or $version -notmatch '^\d+\.\d+\.\d+(-[A-Za-z0-9.-]+)?$') { throw "Check studio dependencies." }
    $numeric = ($version.Split("-")[0] -replace "\.", ",") + ",0"
    $metadata = Join-Path $work "version.txt"
    $icon = Join-Path $work "Studio.ico"
    & $Python "scripts/studio-icon.py" $icon
    if ($LASTEXITCODE) { throw "Icon build failed." }
    @"
VSVersionInfo(
  ffi=FixedFileInfo(filevers=($numeric),prodvers=($numeric),mask=0x3f,flags=0,OS=0x40004,fileType=1,subtype=0,date=(0,0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('FileDescription', '$name'),
      StringStruct('FileVersion', '$version'),
      StringStruct('OriginalFilename', '$name.exe'),
      StringStruct('ProductName', '$name'),
      StringStruct('ProductVersion', '$version')
    ])]),
    VarFileInfo([VarStruct('Translation',[1033,1200])])
  ])
"@ | Set-Content -Encoding ascii -LiteralPath $metadata
    $flags = @("--onefile","--windowed","--noupx","--log-level","WARN","--name",$name,
               "--version-file",$metadata,"--icon",$icon,"--specpath",$work,
               "--distpath",$Output,"--workpath",$work,"--paths",$UnityRoot,"--paths",$root,
               "--exclude-module","PySide6.QtWebEngineWidgets","--exclude-module","PySide6.QtWebEngineCore",
               "--paths",(Join-Path $root "Translator++"),"--collect-submodules","uvicorn",
               "--hidden-import","api","--hidden-import","llm","--exclude-module","tkinter",
               "--exclude-module","PIL","--exclude-module","webbrowser")
    $project = [xml](Get-Content -LiteralPath (Join-Path $UnityRoot "SakuraTranslate\SakuraTranslate.csproj") -Raw)
    $pluginVersion = ($project.SelectSingleNode("//PropertyGroup/Version")).InnerText
    foreach ($runtime in @("Mono","IL2CPP")) {
        $build = if ($runtime -eq "Mono") { "Release/net3.5" } else { "IL2CPPRelease/net6.0" }
        $dll = (Resolve-Path -LiteralPath (Join-Path $UnityRoot "SakuraTranslate/bin/$build/SakuraTranslate.dll")).Path
        if ((Get-Item -LiteralPath $dll).VersionInfo.ProductVersion.Split("+")[0] -ne $pluginVersion) {
            throw "Rebuild $runtime for plugin version $pluginVersion."
        }
        $flags += @("--add-data","$dll;$runtime")
    }
    foreach ($asset in @("studio/theme.qss","studio/mark.svg","studio/arrow.svg","studio/check.svg","studio/up.svg",
                         "web/art.png")) {
        $source = (Resolve-Path -LiteralPath $asset).Path
        $target = Split-Path $asset -Parent
        $flags += @("--add-data","$source;$target")
    }
    & $Python -X utf8 -m PyInstaller @flags studio_main.py
    if ($LASTEXITCODE) { throw "Native build failed. Diagnostics in $work" }
    # The desktop executable reads only user-selected projects. Refuse packaged
    # documentation, tutorial data and test fixtures, even if added by a hook.
    $audit = @'
from PyInstaller.archive.readers import CArchiveReader
import sys
archive = CArchiveReader(sys.argv[1])
for name in archive.toc:
    parts = name.replace(chr(92), "/").casefold().split("/")
    if parts[0] in {"docs", "tests", "studio_tests", "examples"}:
        raise SystemExit("Unexpected data in desktop build: " + name)
'@
    & $Python -X utf8 -c $audit $file
    if ($LASTEXITCODE) { throw "Unexpected development data in the application bundle." }

    & $Python -X utf8 "scripts/studio-notices.py" (Join-Path $Output "licenses")
    if ($LASTEXITCODE) { throw "Third-party notices could not be assembled." }
    if ($Packages) {
        $source = (Resolve-Path -LiteralPath $Packages).Path
        & $Python -X utf8 "scripts/studio-packages.py" $source (Join-Path $Output "packages")
        if ($LASTEXITCODE) { throw "Offline dependency validation failed." }
    }
    if ($Verify) {
        $process = Start-Process -FilePath $file -ArgumentList "--verify-bridge" -WindowStyle Hidden -PassThru -Wait
        if ($process.ExitCode -ne 0) { throw "Native verification returned $($process.ExitCode)." }
        Write-Output "Native verification passed."
    }
    Get-FileHash -Algorithm SHA256 -LiteralPath $file
} finally {
    $env:SAKURA_TRANSLATOR_ROOT = $previous
    Pop-Location
}
