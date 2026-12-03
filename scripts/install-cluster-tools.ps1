[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$destination = Join-Path $PSScriptRoot '../.work/bin'
New-Item -ItemType Directory -Path $destination -Force | Out-Null
function Get-VerifiedDownload($url, $checksumUrl, $target) {
    Invoke-WebRequest -UseBasicParsing -Uri $checksumUrl -OutFile "$target.sha256"
    $expected = ((Get-Content -Raw "$target.sha256").Trim() -split '\s+')[0]
    Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $target
    if ($expected -notmatch '^[0-9a-fA-F]{64}$' -or (Get-FileHash -Algorithm SHA256 $target).Hash -ne $expected) {
        throw "Invalid checksum for $url"
    }
}
$kind = 'https://github.com/kubernetes-sigs/kind/releases/download/v0.29.0/kind-windows-amd64'
Get-VerifiedDownload $kind "$kind.sha256sum" (Join-Path $destination 'kind.exe')
$helm = 'https://get.helm.sh/helm-v3.18.4-windows-amd64.zip'
$archive = Join-Path $destination 'helm.zip'
Get-VerifiedDownload $helm "$helm.sha256sum" $archive
Expand-Archive -Path $archive -DestinationPath $destination -Force
Copy-Item (Join-Path $destination 'windows-amd64/helm.exe') (Join-Path $destination 'helm.exe') -Force
