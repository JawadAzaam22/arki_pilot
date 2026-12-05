# AgriPilot - robust CAWa dataset downloader
# Run from the AgriPilot project root in Windows PowerShell 5.1+ or PowerShell 7+
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$projectRoot = (Get-Location).Path
$destination = Join-Path $projectRoot 'data\external\cawa_raw'
$zipPath = Join-Path $destination 'CAWa_cropType.zip'
$extractPath = Join-Path $destination 'extracted'
$expectedMd5 = '85fd6d224f750fe7f4b7205a35ec22f1'
$sourceUrls = @(
    'https://data.source.coop/idiv/asia-crop-type/CAWa_cropType.zip',
    'https://ndownloader.figshare.com/files/22914353'
)

New-Item -ItemType Directory -Force -Path $destination | Out-Null

Write-Host "Destination: $destination" -ForegroundColor Cyan

# Do not overwrite an existing archive with unknown contents.
if (Test-Path -LiteralPath $zipPath) {
    $existingMd5 = (Get-FileHash -LiteralPath $zipPath -Algorithm MD5).Hash.ToLowerInvariant()
    if ($existingMd5 -ne $expectedMd5) {
        throw "An existing CAWa_cropType.zip has a different MD5 ($existingMd5). It was not overwritten. Rename or move it, then rerun."
    }
    Write-Host 'A verified CAWa archive already exists; reusing it.' -ForegroundColor Green
}
else {
    $temporaryZip = Join-Path $destination 'CAWa_cropType.download.tmp'
    $downloaded = $false
    foreach ($url in $sourceUrls) {
        try {
            Write-Host "Downloading from $url ..." -ForegroundColor Yellow
            Invoke-WebRequest -Uri $url -OutFile $temporaryZip -UseBasicParsing
            if (-not (Test-Path -LiteralPath $temporaryZip)) { throw 'Download did not create a file.' }
            $actualMd5 = (Get-FileHash -LiteralPath $temporaryZip -Algorithm MD5).Hash.ToLowerInvariant()
            if ($actualMd5 -ne $expectedMd5) {
                throw "MD5 mismatch. Expected $expectedMd5, received $actualMd5."
            }
            Move-Item -LiteralPath $temporaryZip -Destination $zipPath
            $downloaded = $true
            Write-Host "Download and MD5 verification succeeded: $zipPath" -ForegroundColor Green
            break
        }
        catch {
            Write-Warning "This source failed: $($_.Exception.Message)"
            if (Test-Path -LiteralPath $temporaryZip) { Remove-Item -LiteralPath $temporaryZip -Force }
        }
    }
    if (-not $downloaded) {
        throw 'Both download sources failed. No unverified archive was retained.'
    }
}

# Extract only into a new folder. Never overwrite an earlier extraction.
if (Test-Path -LiteralPath $extractPath) {
    throw "Extraction folder already exists: $extractPath. Rename it first (do not delete it) and rerun."
}

Write-Host 'Extracting archive...' -ForegroundColor Yellow
Expand-Archive -LiteralPath $zipPath -DestinationPath $extractPath

$files = @(Get-ChildItem -LiteralPath $extractPath -File -Recurse)
if ($files.Count -eq 0) { throw 'Archive extracted but no files were found.' }

# Export a file inventory with SHA256 hashes for reproducibility.
$inventory = foreach ($file in $files) {
    [PSCustomObject]@{
        relative_path = $file.FullName.Substring($extractPath.Length).TrimStart('\')
        extension = $file.Extension
        size_bytes = $file.Length
        sha256 = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
    }
}
$inventoryPath = Join-Path $destination 'cawa_extracted_file_inventory.csv'
$inventory | Export-Csv -LiteralPath $inventoryPath -NoTypeInformation -Encoding UTF8

# Write source and use limitations alongside the raw download.
$readmePath = Join-Path $destination 'SOURCE_README.md'
@'
# CAWa crop-type dataset - source record

- Dataset: A crop type dataset for consistent land cover classification in Central Asia
- Citation: Remelgado, R. et al. (2020), Scientific Data 7:250
- DOI: https://doi.org/10.6084/m9.figshare.12047478.v2
- Figshare article: https://figshare.com/articles/dataset/12047478
- Source Cooperative record: https://source.coop/idiv/asia-crop-type
- License shown by Source Cooperative: CC-BY-4.0 (retain attribution and cite the source)
- Figshare archive ID: 22914353
- Expected archive MD5: 85fd6d224f750fe7f4b7205a35ec22f1

The published dataset reports 8,435 crop-type samples, collected in Uzbekistan and Tajikistan,
with 40 crop classes and collection years 2008, 2011, and 2015-2018. It contains crop labels,
field polygons, polygon quality information, and sample-specific NDVI time series.

IMPORTANT FOR AGRIPILOT:This is external Central Asian training/reference data, not Syrian field data. Keep its origin,
country, year, class, and source metadata. Do not mark these samples as Syrian or observed_verified
for Syria. Validate archive contents and row alignment before deriving any training table.
'@ | Set-Content -LiteralPath $readmePath -Encoding UTF8

$timeSeries = @($files | Where-Object { $_.Name -match 'time.?series.*\.csv$' })
$polygonInfo = @($files | Where-Object { $_.Name -match 'polygon.*info.*\.csv$' })
$shapeFiles = @($files | Where-Object { $_.Extension -ieq '.shp' })
$rdsFiles = @($files | Where-Object { $_.Extension -ieq '.rds' })

Write-Host ''
Write-Host 'Extracted files:' -ForegroundColor Cyan
$files | Select-Object FullName, Length | Format-Table -AutoSize
Write-Host "Inventory: $inventoryPath" -ForegroundColor Green
Write-Host "Source note: $readmePath" -ForegroundColor Green

Write-Host 'Expected dataset components:' -ForegroundColor Cyan
Write-Host "NDVI time-series CSV: $($timeSeries.Count)"
Write-Host "Polygon quality CSV: $($polygonInfo.Count)"
Write-Host "Shapefile (.shp): $($shapeFiles.Count)"
Write-Host "RDS (optional R bundle): $($rdsFiles.Count)"

if ($timeSeries.Count -eq 0 -or $shapeFiles.Count -eq 0) {
    Write-Warning 'The archive was downloaded and verified, but one or more expected components were not found by filename. Inspect the inventory and archive contents before proceeding.'
}
else {
    Write-Host 'CAWa archive downloaded, verified, and extracted. Next: inspect CSV schemas and row alignment; do not train yet.' -ForegroundColor Green
}

Write-Output "CAWa extraction path: $extractPath"
