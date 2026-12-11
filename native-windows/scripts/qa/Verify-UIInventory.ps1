[CmdletBinding()]
param()
$ErrorActionPreference='Stop';$ProgressPreference='SilentlyContinue'
$root=Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$ui=Join-Path $PSScriptRoot 'Invoke-WindowsUI.ps1'
$evidence=Join-Path $root 'docs\06-qa'
$pages=@(
 @{id='sections';field='room-name'},@{id='teachers';field='teachers-name'},@{id='subjects';name='Σύνολο Ωρών/εβδομάδα'},
 @{id='curriculum';field='assignment-subject'},@{id='constraints';name='Αποθήκευση πλέγματος'},@{id='live';name='Live Έλεγχος'},
 @{id='schedule';name='Επανέλεγχος'},@{id='emergency';name='Πρόταση'},@{id='archives';name='Σύνοψη'},
 @{id='duties';field='duty-post-name'},@{id='validation';name='Ευρήματα'},@{id='settings';name='Λειτουργία OpenAI'}
)
$inventory=@()
foreach($page in $pages){
 & $ui -Action invoke -AutomationId "nav-$($page.id)" | Out-Null
 if($page.field){& $ui -Action wait -AutomationId $page.field | Out-Null}else{& $ui -Action wait -Name $page.name | Out-Null}
 $json=& $ui -Action snapshot -IncludeOffscreen
 $json | Set-Content -Encoding UTF8 (Join-Path $evidence "ui-$($page.id)-final.json")
 $rows=$json | ConvertFrom-Json
 $inventory+=@{page=$page.id;loaded=$true;controls=@($rows | Where-Object {$_.type -in @('Button','ComboBox','CheckBox','Edit')} | Select-Object type,name,id,enabled)}
 & $ui -Action capture -Value (Join-Path $evidence "windows-$($page.id)-final.png") | Out-Null
 Write-Output "Verified page: $($page.id)"
}
$inventory | ConvertTo-Json -Depth 6 | Set-Content -Encoding UTF8 (Join-Path $evidence 'windows-screen-inventory.json')
