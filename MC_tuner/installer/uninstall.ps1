# MC Tuner uninstaller: removes the program, the shortcuts and the "Apps & features" entry.
# Files the tool wrote itself (settings, MC_tuner\hw_out, generated projects, backups, logs) can be kept: they are copied
# to the folder "<install dir>.user_files" next to the installation folder when you answer Yes to the question below.
param([switch]$Silent)
$ErrorActionPreference = "Continue"
Add-Type -AssemblyName System.Windows.Forms
$name = "MC Tuner"
$dir = $PSScriptRoot
$running = Get-Process MC_tuner, mc_tuner_engine -ErrorAction SilentlyContinue |
    Where-Object { $_.Path -and $_.Path.StartsWith($dir, [System.StringComparison]::OrdinalIgnoreCase) }
if ($running) {
    if (-not $Silent) { [System.Windows.Forms.MessageBox]::Show("$name is running: close it first.", "$name uninstall", "OK", "Warning") | Out-Null }
    exit 1
}
if (-not $Silent) {
    $r = [System.Windows.Forms.MessageBox]::Show("Remove $name from`n$dir ?", "$name uninstall", "YesNo", "Question")
    if ($r -ne "Yes") { exit 1 }
}
$menu = Join-Path ([Environment]::GetFolderPath("Programs")) $name
Remove-Item $menu -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item (Join-Path ([Environment]::GetFolderPath("Desktop")) "$name.lnk") -Force -ErrorAction SilentlyContinue
Remove-Item "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\MCTuner" -Recurse -Force -ErrorAction SilentlyContinue

$keep = $false
if (-not $Silent) {
    $keep = ([System.Windows.Forms.MessageBox]::Show("Keep your own files (settings, saved reports, generated projects)?`nThey are copied to`n$dir.user_files", "$name uninstall", "YesNo", "Question") -eq "Yes")
}
if ($keep) {
    $dst = "$dir.user_files"
    New-Item -ItemType Directory -Force -Path $dst | Out-Null
    foreach ($rel in "MC_tuner\hw_out", "MC_tuner\backups", "MC_tuner\mc_tuner_settings.json", "MC_tuner\firmware_updates.log", "generated") {
        $p = Join-Path $dir $rel
        if (Test-Path $p) { Copy-Item $p (Join-Path $dst (Split-Path $rel -Leaf)) -Recurse -Force -ErrorAction SilentlyContinue }
    }
}
# the script lives in the folder that is deleted: let a separate process do it after this one has ended
Start-Process cmd.exe -WindowStyle Hidden -ArgumentList "/c ping 127.0.0.1 -n 3 >nul & rmdir /s /q `"$dir`""
