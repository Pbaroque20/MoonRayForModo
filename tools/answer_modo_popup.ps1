# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
# For GUI probes: a test Modo opening a scene that holds items of a plug-in not installed (an Octane item) shows a popup
# and waits, minimized, until it is answered (the user, 2026-12-14: "select yes to all at the popup. it's a prompt that
# it cant find an octane item"). This watches the test Modo's own windows (its process id, -ModoId) and presses the
# button named -Button ("Yes to All") wherever it shows, every -Every seconds for -Minutes. -List: only say which windows
# and buttons the process shows now. Only the process named is touched.
param([int]$ModoId, [string]$Button = 'Yes to All', [int]$Minutes = 40, [int]$Every = 2, [switch]$List)
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$root = [System.Windows.Automation.AutomationElement]::RootElement
$byProcess = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ProcessIdProperty, $ModoId)
$isButton = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)

function Get-Buttons {
    $found = @()
    foreach ($window in $root.FindAll([System.Windows.Automation.TreeScope]::Children, $byProcess)) {
        foreach ($b in $window.FindAll([System.Windows.Automation.TreeScope]::Descendants, $isButton)) {
            $found += [pscustomobject]@{ Window = $window.Current.Name; Name = $b.Current.Name; Element = $b }
        }
    }
    $found
}

if ($List) {
    foreach ($window in $root.FindAll([System.Windows.Automation.TreeScope]::Children, $byProcess)) { 'window: ' + $window.Current.Name }
    Get-Buttons | Where-Object { $_.Name } | ForEach-Object { '  button: [{0}] in {1}' -f $_.Name, $_.Window }
    return
}
$until = (Get-Date).AddMinutes($Minutes)
$seen = @{}
while ((Get-Date) -lt $until) {
    if (-not (Get-Process -Id $ModoId -ErrorAction SilentlyContinue)) { 'Modo ' + $ModoId + ' has ended'; return }
    # Every window the process shows, said once as it first appears, with its buttons: a popup whose button is named
    # otherwise shows up here. Desktop-wide too, for a dialog Windows gives no owning process of Modo's.
    foreach ($window in $root.FindAll([System.Windows.Automation.TreeScope]::Children, [System.Windows.Automation.Condition]::TrueCondition)) {
        $name = $window.Current.Name
        $owner = $window.Current.ProcessId
        if ($owner -ne $ModoId -and $name -notmatch 'Modo|Octane|plug|missing|item') { continue }
        $id = '{0}|{1}' -f $owner, $name
        if ($seen.ContainsKey($id)) { continue }
        $seen[$id] = $true
        $names = @($window.FindAll([System.Windows.Automation.TreeScope]::Descendants, $isButton) | ForEach-Object { $_.Current.Name } | Where-Object { $_ }) -join '|'
        '{0:HH:mm:ss} window "{1}" (process {2}): buttons [{3}]' -f (Get-Date), $name, $owner, $names
    }
    foreach ($b in Get-Buttons) {
        if ($b.Name -and $b.Name.Replace('&', '') -ieq $Button) {
            try {
                $b.Element.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
                '{0:HH:mm:ss} pressed [{1}] in "{2}"' -f (Get-Date), $b.Name, $b.Window
            } catch { 'could not press: ' + $_.Exception.Message }
        }
    }
    Start-Sleep -Seconds $Every
}
'watched ' + $Minutes + ' min'
