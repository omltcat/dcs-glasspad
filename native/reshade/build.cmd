@echo off
setlocal
cd /d "%~dp0"
set "TMP=%CD%"
set "TEMP=%CD%"
rem Find the host C++ tools without depending on a particular VS edition.
set "VC="
for /f "usebackq tokens=*" %%i in (`"%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VC=%%i"
if not defined VC exit /b 1
call "%VC%\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1
rem Use the SDK selected by the builder. The runtime DLL is supplied separately.
if not exist "%RESHADE_SDK_INCLUDE%\reshade.hpp" exit /b 2
set "DEST=..\..\assets\reshade"
if not exist "%DEST%" mkdir "%DEST%"
cl /nologo /EHsc /utf-8 /O2 /MT /std:c++17 /W3 /I "%RESHADE_SDK_INCLUDE%" /LD capture.cpp dxguid.lib user32.lib /link /OUT:"%DEST%\GlassPad.addon64" || exit /b 1
