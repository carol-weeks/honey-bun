; SPDX-License-Identifier: AGPL-3.0-or-later
; Honey Bun for Windows: installs for this user only (no administrator rights needed).
Unicode true
!include "MUI2.nsh"
Name "Honey Bun"
OutFile "${OUT}"
InstallDir "$LOCALAPPDATA\Programs\Honey Bun"
RequestExecutionLevel user
SetCompressor /SOLID lzma
!define UKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\HoneyBun"
!define MUI_ICON "${SRC}/icon.ico"
!insertmacro MUI_PAGE_LICENSE "${SRC}/LICENSE.txt"
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\HoneyBun.exe"
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"
!macro AskToStop
  ; Asks a running Honey Bun, and its server, to stop by themselves.
  IfFileExists "$LOCALAPPDATA\Honey Bun Data\*.*" 0 +4
  FileOpen $0 "$LOCALAPPDATA\Honey Bun Data\quit-please" w
  FileClose $0
  Sleep 1500
  IfFileExists "$LOCALAPPDATA\Honey Bun Data\server\*.*" 0 +4
  FileOpen $0 "$LOCALAPPDATA\Honey Bun Data\server\stop-please" w
  FileClose $0
  Sleep 2500
!macroend
Section
  !insertmacro AskToStop
  SetOutPath "$INSTDIR"
  File /r "${SRC}/*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateShortcut "$SMPROGRAMS\Honey Bun.lnk" "$INSTDIR\HoneyBun.exe" "" "$INSTDIR\icon.ico"
  CreateShortcut "$DESKTOP\Honey Bun.lnk" "$INSTDIR\HoneyBun.exe" "" "$INSTDIR\icon.ico"
  WriteRegStr HKCU "${UKEY}" "DisplayName" "Honey Bun"
  WriteRegStr HKCU "${UKEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UKEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
SectionEnd
Section "Uninstall"
  !insertmacro AskToStop
  Delete "$SMPROGRAMS\Honey Bun.lnk"
  Delete "$DESKTOP\Honey Bun.lnk"
  RMDir /r "$LOCALAPPDATA\Programs\Honey Bun"
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "Honey Bun"
  DeleteRegKey HKCU "${UKEY}"
SectionEnd
