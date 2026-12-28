; SPDX-License-Identifier: AGPL-3.0-or-later
; Sona Share for Windows: installs for this user only (no administrator rights needed).
Unicode true
!include "MUI2.nsh"
Name "Sona Share"
OutFile "${OUT}"
InstallDir "$LOCALAPPDATA\Programs\Sona Share"
RequestExecutionLevel user
SetCompressor /SOLID lzma
!define UKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\SonaShare"
!define MUI_ICON "${SRC}/icon.ico"
!insertmacro MUI_PAGE_LICENSE "${SRC}/LICENSE.txt"
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\SonaShare.exe"
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"
!macro AskToStop
  ; Asks a running Sona Share, and its server, to stop by themselves.
  IfFileExists "$LOCALAPPDATA\Sona Share Data\*.*" 0 +4
  FileOpen $0 "$LOCALAPPDATA\Sona Share Data\quit-please" w
  FileClose $0
  Sleep 1500
  IfFileExists "$LOCALAPPDATA\Sona Share Data\server\*.*" 0 +4
  FileOpen $0 "$LOCALAPPDATA\Sona Share Data\server\stop-please" w
  FileClose $0
  Sleep 2500
!macroend
Section
  !insertmacro AskToStop
  SetOutPath "$INSTDIR"
  File /r "${SRC}/*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateShortcut "$SMPROGRAMS\Sona Share.lnk" "$INSTDIR\SonaShare.exe" "" "$INSTDIR\icon.ico"
  CreateShortcut "$DESKTOP\Sona Share.lnk" "$INSTDIR\SonaShare.exe" "" "$INSTDIR\icon.ico"
  WriteRegStr HKCU "${UKEY}" "DisplayName" "Sona Share"
  WriteRegStr HKCU "${UKEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UKEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
SectionEnd
Section "Uninstall"
  !insertmacro AskToStop
  Delete "$SMPROGRAMS\Sona Share.lnk"
  Delete "$DESKTOP\Sona Share.lnk"
  RMDir /r "$LOCALAPPDATA\Programs\Sona Share"
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "Sona Share"
  DeleteRegKey HKCU "${UKEY}"
SectionEnd
