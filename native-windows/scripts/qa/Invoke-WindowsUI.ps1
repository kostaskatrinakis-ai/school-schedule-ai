[CmdletBinding()]
param([ValidateSet('snapshot','invoke','set','select','toggle','expand','collapse','wait','reveal','capture','scroll','close')][string]$Action='snapshot',[string]$Name,[string]$ControlType,[string]$AutomationId,[string]$Value,[int]$Index=0,[switch]$IncludeOffscreen,[string]$ExecutablePath,[string]$WindowName,[switch]$PreserveFocus)
$ErrorActionPreference='Stop';$ProgressPreference='SilentlyContinue'
Add-Type -TypeDefinition 'using System;using System.Runtime.InteropServices;public class QADpi { [DllImport("user32.dll")] public static extern bool SetProcessDpiAwarenessContext(IntPtr value); }'
[QADpi]::SetProcessDpiAwarenessContext([IntPtr]::new(-4)) | Out-Null
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$process=Get-Process SchoolScheduleAI | Where-Object {if($ExecutablePath){$_.Path -eq $ExecutablePath}else{$_.Path -like '*SchoolScheduleAI-QA*'}} | Select-Object -First 1
if(!$process){throw 'QA application is not running.'}
function Get-QAElements {
    for($attempt=0;$attempt -lt 8;$attempt++){try {
    $condition=New-Object Windows.Automation.PropertyCondition([Windows.Automation.AutomationElement]::ProcessIdProperty,$process.Id)
    $windows=[Windows.Automation.AutomationElement]::RootElement.FindAll([Windows.Automation.TreeScope]::Children,$condition)
    $items=New-Object System.Collections.Generic.List[Windows.Automation.AutomationElement]
    foreach($window in $windows){$items.Add($window);foreach($element in $window.FindAll([Windows.Automation.TreeScope]::Descendants,[Windows.Automation.Condition]::TrueCondition)){$items.Add($element)}}
    if($WindowName){
        $selected=$items | Where-Object {$_.Current.ControlType -eq [Windows.Automation.ControlType]::Window -and $_.Current.Name -eq $WindowName} | Select-Object -First 1
        $items=New-Object System.Collections.Generic.List[Windows.Automation.AutomationElement]
        if($selected){$items.Add($selected);foreach($element in $selected.FindAll([Windows.Automation.TreeScope]::Descendants,[Windows.Automation.Condition]::TrueCondition)){$items.Add($element)}}
    }
    return $items.ToArray()
    } catch [System.Runtime.InteropServices.COMException] { if($attempt -eq 7){throw};Start-Sleep -Milliseconds 250 }}
}
$elements=Get-QAElements
if($Action -eq 'wait') {
    $deadline=[DateTime]::UtcNow.AddSeconds(25)
    do {
        $found=@($elements | Where-Object {($ControlType -eq '' -or ($_.Current.ControlType.ProgrammaticName -eq "ControlType.$ControlType" -and $_.Current.IsEnabled)) -and $(if($AutomationId){$_.Current.AutomationId -eq $AutomationId}else{$_.Current.Name -eq $Name})})
        if($found.Count -gt $Index){@{found=$true;name=$Name;id=$AutomationId}|ConvertTo-Json -Compress;exit}
        Start-Sleep -Milliseconds 250;$elements=Get-QAElements
    } while([DateTime]::UtcNow -lt $deadline)
    throw "Timed out waiting for control: $Name $AutomationId"
}
if($Action -eq 'capture') {
    Add-Type -AssemblyName System.Drawing
    $window=[Windows.Automation.AutomationElement]::FromHandle($process.MainWindowHandle)
    $focus=$elements | Where-Object {$_.Current.IsKeyboardFocusable -and $_.Current.IsEnabled -and !$_.Current.IsOffscreen -and ($_.Current.AutomationId -eq "assistant-composer" -or $_.Current.AutomationId -eq "nav-sections")} | Select-Object -First 1
    if($focus -and !$PreserveFocus){$focus.SetFocus()}
    $bounds=$window.Current.BoundingRectangle
    $bitmap=New-Object System.Drawing.Bitmap([int]$bounds.Width,[int]$bounds.Height)
    $graphics=[System.Drawing.Graphics]::FromImage($bitmap)
    try {$graphics.CopyFromScreen([int]$bounds.X,[int]$bounds.Y,0,0,$bitmap.Size);$bitmap.Save($Value,[System.Drawing.Imaging.ImageFormat]::Png)} finally {$graphics.Dispose();$bitmap.Dispose()}
    @{captured=$Value;width=$bounds.Width;height=$bounds.Height}|ConvertTo-Json -Compress
    exit
}
if($Action -eq 'scroll') {
    $scrolls=@($elements | Where-Object { $_.GetSupportedPatterns() -contains [Windows.Automation.ScrollPattern]::Pattern })
    $pattern=[Windows.Automation.ScrollPattern]$scrolls[$Index].GetCurrentPattern([Windows.Automation.ScrollPattern]::Pattern)
    $pattern.SetScrollPercent(-1,[double]$Value)
    @{scroll=$Index;percent=$Value}|ConvertTo-Json -Compress
    exit
}
if($Action -eq 'snapshot') {
    $result=@()
    foreach($element in $elements){
        $type=$element.Current.ControlType.ProgrammaticName.Replace('ControlType.','')
        if($type -notmatch 'Button|Edit|ComboBox|List|Tab|CheckBox|Text|Data|Window|MenuItem'){continue}
        if(!$IncludeOffscreen -and $element.Current.IsOffscreen){continue}
        $result+=@{type=$type;name=$element.Current.Name;id=$element.Current.AutomationId;enabled=$element.Current.IsEnabled;offscreen=$element.Current.IsOffscreen;bounds=$element.Current.BoundingRectangle.ToString();patterns=@($element.GetSupportedPatterns() | ForEach-Object {$_.ProgrammaticName})}
    }
    $result | ConvertTo-Json -Depth 4 -Compress
    exit
}
$matches=@($elements | Where-Object { (!$ControlType -or $_.Current.ControlType.ProgrammaticName -eq "ControlType.$ControlType") -and $(if($AutomationId){$_.Current.AutomationId -eq $AutomationId}else{$_.Current.Name -eq $Name}) -and ($Action -eq "close" -or $_.Current.IsEnabled) })
if($matches.Count -le $Index){throw "Control not found: $Name $AutomationId"}
$element=$matches[$Index]
switch($Action){
    close { ([Windows.Automation.WindowPattern]$element.GetCurrentPattern([Windows.Automation.WindowPattern]::Pattern)).Close() }
    invoke { 
        if($element.GetSupportedPatterns() -contains [Windows.Automation.InvokePattern]::Pattern){([Windows.Automation.InvokePattern]$element.GetCurrentPattern([Windows.Automation.InvokePattern]::Pattern)).Invoke()}
        elseif($element.GetSupportedPatterns() -contains [Windows.Automation.TogglePattern]::Pattern){([Windows.Automation.TogglePattern]$element.GetCurrentPattern([Windows.Automation.TogglePattern]::Pattern)).Toggle()}
        else {throw "Control has neither Invoke nor Toggle pattern: $Name $AutomationId"}
    }
    set { $element.SetFocus(); ([Windows.Automation.ValuePattern]$element.GetCurrentPattern([Windows.Automation.ValuePattern]::Pattern)).SetValue($Value) }
    select { ([Windows.Automation.SelectionItemPattern]$element.GetCurrentPattern([Windows.Automation.SelectionItemPattern]::Pattern)).Select() }
    toggle { ([Windows.Automation.TogglePattern]$element.GetCurrentPattern([Windows.Automation.TogglePattern]::Pattern)).Toggle() }
    reveal { ([Windows.Automation.ScrollItemPattern]$element.GetCurrentPattern([Windows.Automation.ScrollItemPattern]::Pattern)).ScrollIntoView() }
    expand { ([Windows.Automation.ExpandCollapsePattern]$element.GetCurrentPattern([Windows.Automation.ExpandCollapsePattern]::Pattern)).Expand() }
    collapse { ([Windows.Automation.ExpandCollapsePattern]$element.GetCurrentPattern([Windows.Automation.ExpandCollapsePattern]::Pattern)).Collapse() }
}
@{action=$Action;name=$element.Current.Name;id=$element.Current.AutomationId} | ConvertTo-Json -Compress
