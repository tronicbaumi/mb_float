# MC Tuner installer (runs from the self-extracting setup; payload.zip is next to this script).
#   Installs for the current user (no administrator rights needed): the tool writes its settings, logs, generated
#   projects and firmware builds next to itself, so it must live in a writable folder.  Set MC_TUNER_DIR to choose the
#   folder without a dialog;  MC_Tuner_Setup.exe /Q: silent, into %LOCALAPPDATA%\Programs\MC_tuner.
param([string]$Dir = $env:MC_TUNER_DIR, [switch]$Silent)
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.IO.Compression.FileSystem
$name = "MC Tuner"
$version = (Get-Content (Join-Path $PSScriptRoot "VERSION") -ErrorAction SilentlyContinue | Select-Object -First 1)
if (-not $version) { $version = "1.0" }
function Show-Message($text, $icon = "Information") {
    if (-not $Silent) { [System.Windows.Forms.MessageBox]::Show($text, "$name setup", "OK", $icon) | Out-Null }
    else { Write-Host $text }
}
# no spaces in the default path: the firmware is built there with XC-DSC
$default = Join-Path $env:LOCALAPPDATA "Programs\MC_tuner"
if (-not $Dir) {
    if ($Silent) { $Dir = $default }
    else {
        $dlg = New-Object System.Windows.Forms.FolderBrowserDialog
        $dlg.Description = "$name $version - choose the installation folder (a user folder: the tool writes settings, " +
                           "logs and firmware builds there)"
        $dlg.SelectedPath = $default
        $dlg.ShowNewFolderButton = $true
        if ($dlg.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { exit 1 }
        $Dir = $dlg.SelectedPath
    }
}
$Dir = [System.IO.Path]::GetFullPath($Dir)
$zip = Join-Path $PSScriptRoot "payload.zip"
if (-not (Test-Path $zip)) { throw "payload.zip not found next to the installer script" }

# an update: the running program holds its files
$running = Get-Process MC_tuner, mc_tuner_engine -ErrorAction SilentlyContinue |
    Where-Object { $_.Path -and $_.Path.StartsWith($Dir, [System.StringComparison]::OrdinalIgnoreCase) }
if ($running) {
    Show-Message "$name is running from`n$Dir`n`nClose it and start the setup again." "Warning"
    exit 1
}

New-Item -ItemType Directory -Force -Path $Dir | Out-Null
# program files are replaced (the old program folder is removed first), files the user created (settings, hw_out,
# generated projects, backups) stay
$app = Join-Path $Dir "MC_tuner\app"
if (Test-Path $app) { Remove-Item $app -Recurse -Force }
$archive = [System.IO.Compression.ZipFile]::OpenRead($zip)
try {
    $n = $archive.Entries.Count; $i = 0
    foreach ($e in $archive.Entries) {
        $i++
        if ($i % 50 -eq 0) { Write-Progress -Activity "$name $version" -Status "installing into $Dir" -PercentComplete (100 * $i / $n) }
        $dst = Join-Path $Dir $e.FullName
        if ($e.FullName.EndsWith("/")) { New-Item -ItemType Directory -Force -Path $dst | Out-Null; continue }
        New-Item -ItemType Directory -Force -Path (Split-Path $dst) | Out-Null
        [System.IO.Compression.ZipFileExtensions]::ExtractToFile($e, $dst, $true)
    }
} finally { $archive.Dispose() }
Write-Progress -Activity "$name $version" -Completed
Copy-Item (Join-Path $PSScriptRoot "uninstall.ps1") (Join-Path $Dir "uninstall.ps1") -Force
$exe = Join-Path $app "MC_tuner.exe"
$home_ = Join-Path $Dir "MC_tuner"

# shortcuts
$ws = New-Object -ComObject WScript.Shell
$menu = Join-Path ([Environment]::GetFolderPath("Programs")) $name
New-Item -ItemType Directory -Force -Path $menu | Out-Null
function New-Link($path, $target, $args_, $work, $desc) {
    $l = $ws.CreateShortcut($path)
    $l.TargetPath = $target
    if ($args_) { $l.Arguments = $args_ }
    $l.WorkingDirectory = $work
    $l.Description = $desc
    $l.IconLocation = "$exe,0"
    $l.Save()
}
$uninst = "-NoProfile -ExecutionPolicy Bypass -File `"$(Join-Path $Dir 'uninstall.ps1')`""
New-Link (Join-Path $menu "$name.lnk") $exe "" $home_ "Motor control commissioning: identification, tuning, firmware export"
New-Link (Join-Path $menu "$name (simulator).lnk") $exe "--sim" $home_ "MC Tuner with the built-in motor simulator"
New-Link (Join-Path $menu "User guide.lnk") (Join-Path $home_ "README.md") "" $home_ "User guide"
New-Link (Join-Path $menu "Algorithm documentation.lnk") (Join-Path $home_ "docs\ALGORITHMS.md") "" (Join-Path $home_ "docs") "How the parameters are measured and tuned"
New-Link (Join-Path $menu "Firmware (hex, ELF, MPLAB VS Code project).lnk") (Join-Path $Dir "mb_float.X") "" $Dir "Harness firmware to program into the board"
New-Link (Join-Path $menu "Uninstall $name.lnk") "powershell.exe" $uninst $Dir "Remove $name"
New-Link (Join-Path ([Environment]::GetFolderPath("Desktop")) "$name.lnk") $exe "" $home_ "Motor control commissioning: identification, tuning, firmware export"

# entry in "Apps & features"
$key = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\MCTuner"
New-Item -Path $key -Force | Out-Null
Set-ItemProperty $key DisplayName $name
Set-ItemProperty $key DisplayVersion $version
Set-ItemProperty $key Publisher "Microchip Technology Inc."
Set-ItemProperty $key InstallLocation $Dir
Set-ItemProperty $key DisplayIcon $exe
Set-ItemProperty $key UninstallString "powershell.exe $uninst"
Set-ItemProperty $key QuietUninstallString "powershell.exe $uninst -Silent"
Set-ItemProperty $key NoModify 1 -Type DWord
Set-ItemProperty $key NoRepair 1 -Type DWord
$size = [int]((Get-ChildItem $Dir -Recurse -File | Measure-Object Length -Sum).Sum / 1KB)
Set-ItemProperty $key EstimatedSize $size -Type DWord

Show-Message ("$name $version is installed in`n$Dir`n`nStart it from the Start menu or the desktop shortcut " +
              "(menu Options > First installation programs the boot loader and the firmware into the board).`n" +
              "The harness firmware is in`n$Dir\mb_float.X\out\mb_float (hex / ELF / update image).")
