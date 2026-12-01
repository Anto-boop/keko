<#
  Control de Keko en segundo plano (sin ventana).
    iniciar     arranca Keko oculto (pythonw) y sigue vivo aunque cierres PowerShell
    detener     apaga Keko
    estado      dice si esta corriendo, en que direccion, si el inicio automatico esta activo y las ultimas lineas del log
    activar     crea la tarea del Programador de tareas: Keko arranca solo cuando inicias sesion
    desactivar  borra esa tarea
    log         muestra el registro en vivo (Ctrl+C para salir)
#>
param([ValidateSet('iniciar', 'detener', 'estado', 'activar', 'desactivar', 'log')][string]$Accion = 'estado')

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$Raiz = $PSScriptRoot
$Script = Join-Path $Raiz 'keko.py'
$Log = Join-Path $Raiz 'logs\keko.log'
$Tarea = 'Keko'
# Puerto: .env (KEKO_PUERTO) manda; si no, keko_config.json; en una instalacion nueva (sin ese archivo), 8765.
$Puerto = 8765
$cfgArchivo = Join-Path $Raiz 'keko_config.json'
$envArchivo = Join-Path $Raiz '.env'
if (Test-Path $cfgArchivo) { $Puerto = [int](Get-Content $cfgArchivo -Raw -Encoding UTF8 | ConvertFrom-Json).puerto }
if (Test-Path $envArchivo) {
    foreach ($l in Get-Content $envArchivo -Encoding UTF8) { if ($l -match '^\s*KEKO_PUERTO\s*=\s*(\d+)') { $Puerto = [int]$Matches[1] } }
}

function Get-PythonW {
    # `python` puede ser un alias de la Tienda; pedimos al propio Python su ruta real.
    $py = (& python -c "import sys; print(sys.executable)").Trim()
    $pyw = Join-Path (Split-Path $py) 'pythonw.exe'
    if (-not (Test-Path $pyw)) { throw "No encuentro pythonw.exe junto a $py" }
    return $pyw
}

function Get-ProcesosKeko {
    # Todos los procesos de Python que ejecutan keko.py (y solo esos: no tocamos otros programas).
    Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -like '*keko.py*' }
}

function Get-Direcciones {
    $linea = if (Test-Path $Log) { Get-Content $Log -Tail 60 -Encoding UTF8 | Where-Object { $_ -match 'Keko en l.nea' } | Select-Object -Last 1 }
    if ($linea -match 'PC: (\S+) \| celular \(mismo Wi-Fi\): (\S+)') { return @($Matches[1], $Matches[2]) }
    return @("http://localhost:$Puerto")
}

function Escribir-Log($texto) {
    if (Test-Path (Split-Path $Log)) { Add-Content -Path $Log -Value ("{0:yyyy-MM-dd HH:mm:ss} INFO    {1}" -f (Get-Date), $texto) -Encoding UTF8 }
}

switch ($Accion) {
    'iniciar' {
        $ya = @(Get-ProcesosKeko)
        if ($ya.Count) {
            Write-Host "Keko ya esta corriendo (pid $($ya[0].ProcessId))."
            Get-Direcciones | ForEach-Object { Write-Host "  $_" }
            return
        }
        if (Get-NetTCPConnection -LocalPort $Puerto -State Listen -ErrorAction SilentlyContinue) {
            throw "El puerto $Puerto lo esta usando otro programa que no es Keko. Cambia 'puerto' en keko_config.json."
        }
        $pyw = Get-PythonW
        $inicio = Get-Date
        Start-Process -FilePath $pyw -ArgumentList "`"$Script`"" -WorkingDirectory $Raiz -WindowStyle Hidden
        for ($i = 0; $i -lt 40; $i++) {
            Start-Sleep -Milliseconds 250
            if (Get-ProcesosKeko) { break }
        }
        if (-not (Get-ProcesosKeko)) {
            Write-Host "Keko NO arranco. Ultimas lineas del registro:" -ForegroundColor Red
            if (Test-Path $Log) { Get-Content $Log -Tail 15 -Encoding UTF8 }
            exit 1
        }
        # esperamos a que el log diga "Keko en linea" (la direccion final, con https si corresponde, se escribe unos instantes despues)
        for ($i = 0; $i -lt 60; $i++) {
            $l = if (Test-Path $Log) { Get-Content $Log -Tail 6 -Encoding UTF8 | Where-Object { $_ -match 'Keko en l.nea' } | Select-Object -Last 1 }
            if ($l -and ([datetime]::ParseExact($l.Substring(0, 19), 'yyyy-MM-dd HH:mm:ss', $null) -ge $inicio.AddSeconds(-1))) { break }
            Start-Sleep -Milliseconds 250
        }
        Write-Host "Keko arranco en segundo plano (sin ventana). Ya puedes cerrar esta consola."
        Get-Direcciones | ForEach-Object { Write-Host "  $_" }
        Write-Host "  Registro: $Log"
    }
    'detener' {
        $ps = @(Get-ProcesosKeko)
        if (-not $ps.Count) { Write-Host "Keko no estaba corriendo."; return }
        foreach ($p in $ps) { Stop-Process -Id $p.ProcessId -Force }
        Start-Sleep -Milliseconds 600
        if (Get-ProcesosKeko) { Write-Host "No pude detener Keko." -ForegroundColor Red; exit 1 }
        Escribir-Log 'Keko detenido con keko_ctl detener.'
        Write-Host "Keko detenido."
    }
    'estado' {
        $ps = @(Get-ProcesosKeko)
        if ($ps.Count) {
            Write-Host "Keko: CORRIENDO (pid $($ps[0].ProcessId), $([IO.Path]::GetFileName($ps[0].ExecutablePath)))" -ForegroundColor Green
            Get-Direcciones | ForEach-Object { Write-Host "  $_" }
        } else { Write-Host "Keko: detenido" -ForegroundColor Yellow }
        $t = Get-ScheduledTask -TaskName $Tarea -ErrorAction SilentlyContinue
        if ($t) { Write-Host "Inicio automatico al iniciar sesion: ACTIVADO (tarea '$Tarea', estado $($t.State))" }
        else { Write-Host "Inicio automatico al iniciar sesion: desactivado" }
        if (Test-Path $Log) { Write-Host "`nUltimas lineas de $Log :"; Get-Content $Log -Tail 8 -Encoding UTF8 }
    }
    'activar' {
        $pyw = Get-PythonW
        $usuario = "$env:USERDOMAIN\$env:USERNAME"
        $tareaAccion = New-ScheduledTaskAction -Execute $pyw -Argument "`"$Script`"" -WorkingDirectory $Raiz
        $disparador = New-ScheduledTaskTrigger -AtLogOn -User $usuario
        $disparador.Delay = 'PT20S'   # damos 20 s a que conecte el Wi-Fi
        $config = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
            -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
        $principal = New-ScheduledTaskPrincipal -UserId $usuario -LogonType Interactive -RunLevel Limited
        Register-ScheduledTask -TaskName $Tarea -Action $tareaAccion -Trigger $disparador -Settings $config -Principal $principal `
            -Description 'Inicia Keko (asistente personal) en segundo plano cuando inicias sesion.' -Force | Out-Null
        Write-Host "Inicio automatico ACTIVADO: Keko arrancara solo (sin ventana) 20 s despues de que inicies sesion."
        Write-Host "  Para desactivarlo: autoinicio_desactivar.bat"
    }
    'desactivar' {
        if (Get-ScheduledTask -TaskName $Tarea -ErrorAction SilentlyContinue) {
            Unregister-ScheduledTask -TaskName $Tarea -Confirm:$false
            Write-Host "Inicio automatico DESACTIVADO. (Si Keko esta corriendo ahora, sigue hasta que lo detengas.)"
        } else { Write-Host "El inicio automatico ya estaba desactivado." }
    }
    'log' {
        if (-not (Test-Path $Log)) { Write-Host "Todavia no hay registro: $Log"; return }
        Get-Content $Log -Tail 40 -Wait -Encoding UTF8
    }
}
