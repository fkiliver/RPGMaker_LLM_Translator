param(
    [string]$Python = "python",
    [string]$Output = (Join-Path $PSScriptRoot "..\dist"),
    [ValidatePattern('^\d+\.\d+\.\d+(-[A-Za-z0-9.-]+)?$')]
    [string]$Version = "0.10.0-preview.1",
    [switch]$CliOnly
)

# Run in a clean Windows x64 environment with requirements.txt and PyInstaller installed.
$ErrorActionPreference = "Stop"
$Output = [IO.Path]::GetFullPath($Output)
$work = Join-Path ([IO.Path]::GetTempPath()) ("RPGMaker-build-" + [guid]::NewGuid().ToString("N"))
$workbench = "RPGMaker-Workbench-v$Version-win-x64"
$numeric = ($Version.Split("-")[0] -replace "\.", ",") + ",0"
$names = if ($CliOnly) { @("main") } else { @($workbench, "main") }
foreach ($name in $names) {
    if (Test-Path -LiteralPath (Join-Path $Output "$name.exe")) {
        throw "Output already exists. Choose an empty output directory."
    }
}
New-Item -ItemType Directory -Path $work, $Output -Force | Out-Null
Push-Location (Join-Path $PSScriptRoot "..")
try {
    & $Python -c "import platform, sys, PyInstaller, fastapi, httpx, requests, tqdm, uvicorn; assert sys.platform == 'win32' and platform.machine().upper() in ('AMD64','X86_64') and sys.maxsize > 2**32"
    if ($LASTEXITCODE) { throw "Check Python x64 and build dependencies." }

    foreach ($name in $names) {
        $description = if ($name -eq "main") { "MTool CLI" } else { "Workbench" }
        $metadata = Join-Path $work "$name-version.txt"
        @"
VSVersionInfo(
  ffi=FixedFileInfo(filevers=($numeric), prodvers=($numeric), mask=0x3f, flags=0, OS=0x40004, fileType=1, subtype=0, date=(0,0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('FileDescription', 'RPGMaker LLM Translator - $description'),
      StringStruct('FileVersion', '$Version'),
      StringStruct('OriginalFilename', '$name.exe'),
      StringStruct('ProductName', 'RPGMaker LLM Translator'),
      StringStruct('ProductVersion', '$Version')
    ])]),
    VarFileInfo([VarStruct('Translation',[1033,1200])])
  ])
"@ | Set-Content -Encoding ascii -LiteralPath $metadata
        $options = @("--onefile", "--console", "--noupx", "--log-level", "WARN", "--name", $name,
                     "--specpath", $work, "--workpath", $work, "--distpath", $Output, "--version-file", $metadata)
        if ($name -eq "main") {
            $options += "Mtool/main.py"
        } else {
            $options += @("--paths", "Translator++", "--collect-submodules", "uvicorn",
                          "--hidden-import", "api", "--hidden-import", "llm")
            foreach ($asset in "index.html","app.js","projects.js","projects.css","library.js","library.css","model-profile.js","game-text.js","review.js","term-review.js","term-review.css","style.css","art.png") {
                $source = (Resolve-Path -LiteralPath "web/$asset").Path
                $options += @("--add-data", "$source;web")
            }
            $options += "workbench.py"
        }
        & $Python -m PyInstaller @options
        if ($LASTEXITCODE) { throw "Build failed for $name. Diagnostic files in $work" }
        Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $Output "$name.exe")
    }
} finally {
    Pop-Location
}
