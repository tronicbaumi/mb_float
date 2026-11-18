# PI Tuner uninstaller: removes the program, the shortcuts and the "Apps & features" entry.
# Files the tool wrote itself (settings, pi_tuner\hw_out, generated projects, backups, logs) are kept in a folder
# "PI Tuner user files" next to the installation folder... unless you answer No to the question below.
param([switch]$Silent)
$ErrorActionPreference = "Continue"
Add-Type -AssemblyName System.Windows.Forms
$name = "PI Tuner"
$dir = $PSScriptRoot
if (-not $Silent) {
    $r = [System.Windows.Forms.MessageBox]::Show("Remove $name from`n$dir ?", "$name uninstall", "YesNo", "Question")
    if ($r -ne "Yes") { exit 1 }
}
$menu = Join-Path ([Environment]::GetFolderPath("Programs")) $name
Remove-Item $menu -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item (Join-Path ([Environment]::GetFolderPath("Desktop")) "$name.lnk") -Force -ErrorAction SilentlyContinue
Remove-Item "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\PITuner" -Recurse -Force -ErrorAction SilentlyContinue

$keep = $false
if (-not $Silent) {
    $keep = ([System.Windows.Forms.MessageBox]::Show("Keep your own files (settings, saved reports, generated projects)?`nThey are copied to`n$dir.user_files", "$name uninstall", "YesNo", "Question") -eq "Yes")
}
if ($keep) {
    $dst = "$dir.user_files"
    New-Item -ItemType Directory -Force -Path $dst | Out-Null
    foreach ($rel in "pi_tuner\hw_out", "pi_tuner\backups", "pi_tuner\pi_tuner_settings.json", "pi_tuner\firmware_updates.log", "generated") {
        $p = Join-Path $dir $rel
        if (Test-Path $p) { Copy-Item $p (Join-Path $dst (Split-Path $rel -Leaf)) -Recurse -Force -ErrorAction SilentlyContinue }
    }
}
# the script lives in the folder that is deleted: let a separate process do it after this one has ended
Start-Process cmd.exe -WindowStyle Hidden -ArgumentList "/c ping 127.0.0.1 -n 3 >nul & rmdir /s /q `"$dir`""
