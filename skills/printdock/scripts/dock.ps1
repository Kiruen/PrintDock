param(
 [ValidateSet('status','find','asset','events','plate','evidence','diagnostics')][string]$Action='status',
 [string]$Query, [string]$Id, [string]$Part,
 [ValidateRange(1,12)][int]$Copies=1,
 [ValidateSet('p1s','a1')][string]$Printer='p1s',
 [ValidateSet('PLA','PETG')][string]$Material='PETG'
)
$ErrorActionPreference='Stop'
if ($env:PRINTDOCK_URL -and $env:PRINTDOCK_READ_TOKEN) {
 $url=$env:PRINTDOCK_URL
 $token=$env:PRINTDOCK_READ_TOKEN
} else {
 $client=Get-Content -LiteralPath (Join-Path $HOME '.printdock/client.json') -Raw | ConvertFrom-Json
 $url=$client.url
 $token=$client.token
}
if (([uri]$url).Scheme -ne 'https' -or !$token) { throw 'Missing trusted HTTPS configuration' }
$options=@{Headers=@{Authorization="Bearer $token"};MaximumRedirection=0;TimeoutSec=120}
if ($Action -in @('asset','plate') -and $Id -notmatch '^[a-f0-9]{64}$') {throw 'Invalid asset id'}
$route=switch ($Action) {
 status {'printers'}
 events {'events?limit=25'}
 diagnostics {'diagnostics'}
 evidence {"evidence/$Printer"}
 find {"library/search?limit=10&q="+[uri]::EscapeDataString($Query)}
 asset {"library/assets/$Id"}
 plate {
  if($Part -notmatch '^\d+$'){throw 'Exact instance id required'}
  $options.Method='Post'
  $options.ContentType='application/json'
  $options.Body=@{asset=$Id;part=$Part;copies=$Copies;printer=$Printer;material=$Material}|ConvertTo-Json
  'library/plates'
 }
}
$result=Invoke-RestMethod -Uri ($url.TrimEnd('/')+'/api/'+$route) @options
ConvertTo-Json -Depth 12 -InputObject $result
