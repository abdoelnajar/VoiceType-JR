# Packages both speech models into GitHub-Release-ready ZIP files (< 2 GB each)
# and prints their exact sizes + SHA-256 hashes for VoiceType.iss.
$ErrorActionPreference = 'Stop'
$OutDir = 'F:\VoiceType\installer\release_assets'
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

$models = @(
  @{ Name = 'arabic-ft-v3-ct2-int8'; Src = 'F:\VoiceType\models\arabic-ft-v3-ct2-int8' },
  @{ Name = 'large-v3-turbo';        Src = 'F:\VoiceType\models\large-v3-turbo' }
)

foreach ($m in $models) {
  $zip = Join-Path $OutDir "$($m.Name).zip"
  if (Test-Path $zip) { Remove-Item $zip -Force }
  Write-Host "Packing $($m.Name) -> $zip (using tar.exe, fast) ..."
  # Store already-compressed model.bin cleanly without wasting CPU
  Push-Location $m.Src
  try {
    & tar.exe -a -c -f $zip *
    if ($LASTEXITCODE -ne 0) { throw "tar failed for $($m.Name)" }
  } finally {
    Pop-Location
  }
  $sizeGB = [math]::Round((Get-Item $zip).Length / 1GB, 3)
  $hash = (Get-FileHash $zip -Algorithm SHA256).Hash.ToLower()
  $status = if ($sizeGB -lt 1.98) { 'OK (< 2 GB GitHub limit)' } else { 'TOO BIG FOR GITHUB!' }
  Write-Host "  SIZE: $sizeGB GB  [$status]"
  Write-Host "  SHA256: $hash"
}
