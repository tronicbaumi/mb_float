# PI Tuner installer (runs from the self-extracting setup; payload.zip is next to this script).
#   Installs for the current user (no administrator rights needed): the tool writes its settings, logs and saved
#   files next to itself, so it must live in a writable folder.  Set PITUNER_DIR to choose the folder without a dialog.
param([string]$Dir = $env:PITUNER_DIR, [switch]$Silent)
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Windows.Forms
$name = "PI Tuner"
$version = (Get-Content (Join-Path $PSScriptRoot "VERSION") -ErrorAction SilentlyContinue | Select-Object -First 1)
if (-not $version) { $version = "1.0" }
$default = Join-Path $env:LOCALAPPDATA "Programs\$name"
if (-not $Dir) {
    if ($Silent) { $Dir = $default }
    else {
        $dlg = New-Object System.Windows.Forms.FolderBrowserDialog
        $dlg.Description = "$name $version - choose the installation folder (a user folder, the tool writes settings and logs there)"
        $dlg.SelectedPath = $default
        $dlg.ShowNewFolderButton = $true
        if ($dlg.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { exit 1 }
        $Dir = $dlg.SelectedPath
    }
}
$zip = Join-Path $PSScriptRoot "payload.zip"
if (-not (Test-Path $zip)) { throw "payload.zip not found next to the installer script" }
New-Item -ItemType Directory -Force -Path $Dir | Out-Null
# program files are replaced, files the user created (settings, hw_out, generated projects, backups) stay
Expand-Archive -Path $zip -DestinationPath $Dir -Force
Copy-Item (Join-Path $PSScriptRoot "uninstall.ps1") (Join-Path $Dir "uninstall.ps1") -Force
$exe = Join-Path $Dir "pi_tuner\pi_tuner_gui.exe"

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
New-Link (Join-Path $menu "$name.lnk") $exe "" (Join-Path $Dir "pi_tuner") "Motor identification and controller tuning"
New-Link (Join-Path $menu "$name (simulator).lnk") $exe "--sim" (Join-Path $Dir "pi_tuner") "PI Tuner with the built-in motor simulator"
New-Link (Join-Path $menu "Algorithm documentation.lnk") (Join-Path $Dir "pi_tuner\docs\ALGORITHMS.md") "" (Join-Path $Dir "pi_tuner\docs") "How the parameters are measured and tuned"
New-Link (Join-Path $menu "User guide.lnk") (Join-Path $Dir "pi_tuner\README.md") "" (Join-Path $Dir "pi_tuner") "User guide"
New-Link (Join-Path $menu "Firmware (hex, ELF, MPLAB VS Code project).lnk") (Join-Path $Dir "mb_float.X") "" $Dir "Harness firmware to program into the board"
New-Link (Join-Path $menu "Uninstall $name.lnk") "powershell.exe" "-NoProfile -ExecutionPolicy Bypass -File `"$(Join-Path $Dir 'uninstall.ps1')`"" $Dir "Remove $name"
New-Link (Join-Path ([Environment]::GetFolderPath("Desktop")) "$name.lnk") $exe "" (Join-Path $Dir "pi_tuner") "Motor identification and controller tuning"

# entry in "Apps & features"
$key = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\PITuner"
New-Item -Path $key -Force | Out-Null
Set-ItemProperty $key DisplayName $name
Set-ItemProperty $key DisplayVersion $version
Set-ItemProperty $key Publisher "MCAF float tuner"
Set-ItemProperty $key InstallLocation $Dir
Set-ItemProperty $key DisplayIcon $exe
Set-ItemProperty $key UninstallString "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$(Join-Path $Dir 'uninstall.ps1')`""
Set-ItemProperty $key NoModify 1 -Type DWord
Set-ItemProperty $key NoRepair 1 -Type DWord
$size = [int]((Get-ChildItem $Dir -Recurse -File | Measure-Object Length -Sum).Sum / 1KB)
Set-ItemProperty $key EstimatedSize $size -Type DWord

if (-not $Silent) {
    [System.Windows.Forms.MessageBox]::Show(
        "$name $version is installed in`n$Dir`n`nStart it from the Start menu or the desktop shortcut.`n" +
        "The harness firmware to program into the board is in`n$Dir\mb_float.X\dist\default\production (hex / ELF).",
        "$name setup", "OK", "Information") | Out-Null
}
