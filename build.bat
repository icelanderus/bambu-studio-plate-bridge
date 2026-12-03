@echo off
setlocal
set CSC=C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe
set WPF=C:\Windows\Microsoft.NET\Framework64\v4.0.30319\WPF

if not exist "%CSC%" (
    echo ERROR: .NET Framework 4.x csc.exe not found at %CSC%
    pause
    exit /b 1
)

echo Compiling BambuStudioPlateBridge.exe...
"%CSC%" /nologo /optimize+ /target:winexe /out:"%~dp0BambuStudioPlateBridge.exe" ^
  /r:System.dll ^
  /r:System.Core.dll ^
  /r:System.Drawing.dll ^
  /r:System.Management.dll ^
  /r:System.Web.Extensions.dll ^
  /r:System.Windows.Forms.dll ^
  /r:System.Xaml.dll ^
  /r:"%WPF%\WindowsBase.dll" ^
  /r:"%WPF%\PresentationCore.dll" ^
  /r:"%WPF%\PresentationFramework.dll" ^
  "%~dp0BambuStudioPlateBridge.cs"

if errorlevel 1 (
    echo Build failed! Make sure BambuStudioPlateBridge.exe is closed first.
    pause
    exit /b 1
)

echo Build succeeded: %~dp0BambuStudioPlateBridge.exe
pause
